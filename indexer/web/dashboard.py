"""Queries behind the dashboard pages. Templates only format what these return."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import ColumnElement, and_, func, not_, or_, select
from sqlalchemy.orm import Session, aliased

from indexer.alerts import open_count
from indexer.catalogue import BY_SLUG, GROUPS, Group
from indexer.models import Alert, Company, Job, Platform, Posting, Run, Source

# --- fields ----------------------------------------------------------------------


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    required: bool
    # Keys in runs.field_coverage this field is read from (the lowest share wins).
    run_keys: tuple[str, ...]


FIELDS: tuple[Field, ...] = (
    Field("title", "Title", True, ("title",)),
    Field("company", "Company", True, ("company",)),
    Field("description", "Description", True, ("description_html", "description_text")),
    Field("location", "Location", True, ("location",)),
    Field("source_url", "Source URL", True, ("source_url",)),
    Field("apply_url", "Apply URL", True, ("apply_url",)),
    Field("salary", "Salary", False, ("salary",)),
    Field("employment_type", "Employment type", False, ("employment_type",)),
    Field("remote", "Remote", False, ("remote",)),
    Field("posted_at", "Posted date", False, ("posted_at",)),
    Field("requisition_id", "Requisition ID", False, ("requisition_id",)),
)
FIELDS_BY_KEY = {f.key: f for f in FIELDS}


def _text_filled(column: Any) -> ColumnElement[bool]:
    return and_(column.isnot(None), func.btrim(column) != "")


def filled_expr(key: str) -> ColumnElement[bool]:
    """SQL condition: the posting has this field filled. Mirrors JobRecord.filled()."""
    match key:
        case "description":
            return and_(
                _text_filled(Posting.description_html), _text_filled(Posting.description_text)
            )
        case "salary":
            return or_(
                Posting.salary_min.isnot(None),
                Posting.salary_max.isnot(None),
                _text_filled(Posting.salary_raw),
            )
        case "posted_at":
            return Posting.posted_at.isnot(None)
        case "title" | "company" | "location" | "source_url" | "apply_url":
            return _text_filled(getattr(Posting, key))
        case "employment_type" | "remote" | "requisition_id":
            return _text_filled(getattr(Posting, key))
    raise KeyError(key)


Judgement = Literal["good", "bad", "warn", "na", "empty", "scale"]


def judge(f: Field, share: float | None, provides: dict[str, Any]) -> Judgement:
    """How a coverage cell is coloured (CLAUDE.md section 10, missing-field rules).

    Required fields below 100% are bad. Optional fields the platform provides are shaded
    by share, and flagged when none are filled. Optional fields the platform does not
    provide are shown as not applicable.
    """
    if share is None:
        return "empty"
    if f.required:
        return "good" if share >= 1 else "bad"
    if not provides.get(f.key):
        return "na"
    return "warn" if share == 0 else "scale"


# --- overview --------------------------------------------------------------------

FAILED_STATUSES = ("failed",)
SUCCESS_STATUSES = ("ok", "partial")


@dataclass
class PlatformTile:
    slug: str
    name: str
    status: str
    kind: str
    sources: int
    open_postings: int


@dataclass
class StaleSource:
    id: int
    platform: str
    identifier: str
    company_name: str | None
    last_success_at: datetime | None
    refresh_interval_s: int


@dataclass
class Overview:
    open_postings: int
    sources: int
    runs_24h: int
    failed_24h: int
    stale: list[StaleSource]
    open_alerts: int
    groups: list[tuple[Group, str, list[PlatformTile]]]
    status_counts: dict[str, int]

    @property
    def failure_rate(self) -> float | None:
        return self.failed_24h / self.runs_24h if self.runs_24h else None


def overview(session: Session, now: datetime | None = None) -> Overview:
    now = now or datetime.now(UTC)
    since = now - timedelta(hours=24)

    open_by_platform = dict(
        session.execute(
            select(Source.platform_id, func.count(Posting.id))
            .join(Posting, Posting.source_id == Source.id)
            .where(Posting.status == "open")
            .group_by(Source.platform_id)
        ).all()
    )
    sources_by_platform = dict(
        session.execute(
            select(Source.platform_id, func.count())
            .where(Source.active)
            .group_by(Source.platform_id)
        ).all()
    )
    platforms = session.scalars(select(Platform)).all()

    by_group: dict[Group | None, list[PlatformTile]] = {}
    status_counts: dict[str, int] = {}
    for p in platforms:
        tile = PlatformTile(
            slug=p.slug,
            name=p.name,
            status=p.build_status,
            kind=p.kind,
            sources=sources_by_platform.get(p.id, 0),
            open_postings=open_by_platform.get(p.id, 0),
        )
        entry = BY_SLUG.get(p.slug)
        by_group.setdefault(entry.group if entry else None, []).append(tile)
        status_counts[p.build_status] = status_counts.get(p.build_status, 0) + 1
    order = {slug: i for i, slug in enumerate(BY_SLUG)}
    groups: list[tuple[Group, str, list[PlatformTile]]] = []
    for group, label in GROUPS.items():
        tiles = sorted(by_group.get(group, []), key=lambda t: order[t.slug])
        groups.append((group, label, tiles))
    if by_group.get(None):  # rows not in the catalogue
        groups.append(("?", "Not in the catalogue", by_group[None]))  # type: ignore[arg-type]

    runs_24h, failed_24h = session.execute(
        select(
            func.count(),
            func.count().filter(Run.status.in_(FAILED_STATUSES)),
        ).where(Run.started_at >= since, Run.status != "running")
    ).one()

    return Overview(
        open_postings=sum(open_by_platform.values()),
        sources=sum(sources_by_platform.values()),
        runs_24h=runs_24h,
        failed_24h=failed_24h,
        stale=stale_sources(session, now),
        open_alerts=open_count(session),
        groups=groups,
        status_counts=status_counts,
    )


def stale_sources(session: Session, now: datetime | None = None) -> list[StaleSource]:
    """Active sources with no successful run within twice their refresh interval.

    A source that has never had a successful run counts as stale.
    """
    now = now or datetime.now(UTC)
    last_success = (
        select(Run.source_id, func.max(Run.finished_at).label("at"))
        .where(Run.status.in_(SUCCESS_STATUSES))
        .group_by(Run.source_id)
        .subquery()
    )
    rows = session.execute(
        select(Source, Platform.slug, last_success.c.at)
        .join(Platform)
        .outerjoin(last_success, last_success.c.source_id == Source.id)
        .where(Source.active)
        .order_by(last_success.c.at.asc().nulls_first(), Platform.slug, Source.identifier)
    ).all()
    stale = []
    for source, slug, at in rows:
        if at is None or at < now - timedelta(seconds=2 * source.refresh_interval_s):
            stale.append(
                StaleSource(
                    id=source.id,
                    platform=slug,
                    identifier=source.identifier,
                    company_name=source.company_name,
                    last_success_at=at,
                    refresh_interval_s=source.refresh_interval_s,
                )
            )
    return stale


# --- field coverage ----------------------------------------------------------------


@dataclass
class CoverageCell:
    field: Field
    filled: int
    total: int
    judgement: Judgement

    @property
    def share(self) -> float | None:
        return self.filled / self.total if self.total else None


@dataclass
class CoverageRow:
    slug: str
    name: str
    status: str
    total: int
    cells: list[CoverageCell]


def coverage_matrix(session: Session, platform_slug: str | None = None) -> list[CoverageRow]:
    """Share of open postings with each field filled, per platform that has postings."""
    columns = [func.count().filter(filled_expr(f.key)).label(f.key) for f in FIELDS]
    query = (
        select(Platform.slug, func.count().label("total"), *columns)
        .select_from(Posting)
        .join(Source, Posting.source_id == Source.id)
        .join(Platform, Source.platform_id == Platform.id)
        .where(Posting.status == "open")
        .group_by(Platform.slug)
        .order_by(Platform.slug)
    )
    if platform_slug:
        query = query.where(Platform.slug == platform_slug)
    counts = {r.slug: r for r in session.execute(query)}
    platforms = session.scalars(
        select(Platform).where(Platform.slug.in_(counts)).order_by(Platform.slug)
    ).all()
    rows = []
    for p in platforms:
        r = counts[p.slug]
        cells = []
        for f in FIELDS:
            n = getattr(r, f.key)
            share = n / r.total if r.total else None
            cells.append(CoverageCell(f, n, r.total, judge(f, share, p.provides)))
        rows.append(CoverageRow(p.slug, p.name, p.build_status, r.total, cells))
    return rows


# --- platform page -----------------------------------------------------------------


@dataclass
class SourceSummary:
    id: int
    identifier: str
    company_name: str | None
    url: str | None
    active: bool
    open_postings: int
    consecutive_failures: int
    last_run: Run | None
    last_success_at: datetime | None


@dataclass
class RunCoverage:
    """One field's coverage on the latest successful run of each source vs the run before."""

    field: Field
    latest: float | None  # every source's latest successful run
    previous: float | None  # the successful run before it, for sources that have one
    # Latest minus previous over the same sources only, so a newly added source
    # does not show up as a coverage change.
    delta: float | None
    judgement: Judgement


@dataclass
class Sample:
    posting: Posting
    source_identifier: str
    missing: dict[str, Judgement] = field(default_factory=dict)


@dataclass
class PlatformPage:
    platform: Platform
    group: Group | None
    sources: list[SourceSummary]
    coverage: CoverageRow | None
    run_coverage: list[RunCoverage]
    runs: list[tuple[Run, str]]
    samples: list[Sample]
    sample_total: int
    missing_filter: Field | None


def platform_page(
    session: Session,
    slug: str,
    *,
    missing: str | None = None,
    sample_limit: int = 25,
) -> PlatformPage | None:
    platform = session.scalars(select(Platform).where(Platform.slug == slug)).one_or_none()
    if platform is None:
        return None
    missing_field = FIELDS_BY_KEY.get(missing) if missing else None

    open_counts = dict(
        session.execute(
            select(Posting.source_id, func.count())
            .join(Source, Posting.source_id == Source.id)
            .where(Source.platform_id == platform.id, Posting.status == "open")
            .group_by(Posting.source_id)
        ).all()
    )
    sources = session.scalars(
        select(Source).where(Source.platform_id == platform.id).order_by(Source.identifier)
    ).all()
    source_ids = [s.id for s in sources]

    # Latest run, latest successful run and the successful run before it, per source.
    ranked = (
        select(
            Run.id,
            Run.source_id,
            func.row_number()
            .over(partition_by=Run.source_id, order_by=Run.id.desc())
            .label("n_any"),
        )
        .where(Run.source_id.in_(source_ids))
        .subquery()
    )
    latest_ids = session.scalars(select(ranked.c.id).where(ranked.c.n_any == 1)).all()
    latest = {r.source_id: r for r in session.scalars(select(Run).where(Run.id.in_(latest_ids)))}

    ok_ranked = (
        select(
            Run.id,
            Run.source_id,
            func.row_number().over(partition_by=Run.source_id, order_by=Run.id.desc()).label("n"),
        )
        .where(Run.source_id.in_(source_ids), Run.status.in_(SUCCESS_STATUSES))
        .subquery()
    )
    ok_rows = session.execute(
        select(ok_ranked.c.n, Run).join(Run, Run.id == ok_ranked.c.id).where(ok_ranked.c.n <= 2)
    ).all()
    latest_ok = {r.source_id: r for n, r in ok_rows if n == 1}
    previous_ok = {r.source_id: r for n, r in ok_rows if n == 2}

    summaries = [
        SourceSummary(
            id=s.id,
            identifier=s.identifier,
            company_name=s.company_name,
            url=s.url,
            active=s.active,
            open_postings=open_counts.get(s.id, 0),
            consecutive_failures=s.consecutive_failures,
            last_run=latest.get(s.id),
            last_success_at=latest_ok[s.id].finished_at if s.id in latest_ok else None,
        )
        for s in sources
    ]

    both = [s for s in latest_ok if s in previous_ok]
    run_coverage = []
    for f in FIELDS:
        latest_share = _weighted_share(f, latest_ok.values())
        prev_share = _weighted_share(f, (previous_ok[s] for s in both))
        same_sources = _weighted_share(f, (latest_ok[s] for s in both))
        delta = (
            same_sources - prev_share
            if same_sources is not None and prev_share is not None
            else None
        )
        run_coverage.append(
            RunCoverage(
                f, latest_share, prev_share, delta, judge(f, latest_share, platform.provides)
            )
        )

    runs = session.execute(
        select(Run, Source.identifier)
        .join(Source, Run.source_id == Source.id)
        .where(Source.platform_id == platform.id)
        .order_by(Run.id.desc())
        .limit(15)
    ).all()

    sample_query = (
        select(Posting, Source.identifier)
        .join(Source, Posting.source_id == Source.id)
        .where(Source.platform_id == platform.id, Posting.status == "open")
    )
    if missing_field:
        sample_query = sample_query.where(not_(filled_expr(missing_field.key)))
    sample_total = session.scalar(select(func.count()).select_from(sample_query.subquery())) or 0
    sample_rows = session.execute(
        sample_query.order_by(Posting.last_seen_at.desc(), Posting.id.desc()).limit(sample_limit)
    ).all()
    samples = [Sample(p, ident, missing_fields(p, platform.provides)) for p, ident in sample_rows]

    coverage = coverage_matrix(session, slug)
    return PlatformPage(
        platform=platform,
        group=BY_SLUG[slug].group if slug in BY_SLUG else None,
        sources=summaries,
        coverage=coverage[0] if coverage else None,
        run_coverage=run_coverage,
        runs=[tuple(r) for r in runs],
        samples=samples,
        sample_total=sample_total,
        missing_filter=missing_field,
    )


def _weighted_share(f: Field, runs: Any) -> float | None:
    """Coverage of one field across runs, weighted by each run's posting count."""
    total = weight = 0.0
    for run in runs:
        cov = run.field_coverage or {}
        values = [cov[k] for k in f.run_keys if k in cov]
        if not values or not run.seen_count:
            continue
        total += min(values) * run.seen_count
        weight += run.seen_count
    return total / weight if weight else None


def missing_fields(posting: Posting, provides: dict[str, Any]) -> dict[str, Judgement]:
    """Fields this posting lacks, with how serious each gap is."""
    out: dict[str, Judgement] = {}
    for f in FIELDS:
        if _posting_filled(posting, f.key):
            continue
        out[f.key] = judge(f, 0.0, provides)
    return out


def _posting_filled(p: Posting, key: str) -> bool:
    def text(v: Any) -> bool:
        return v is not None and str(v).strip() != ""

    match key:
        case "description":
            return text(p.description_html) and text(p.description_text)
        case "salary":
            return p.salary_min is not None or p.salary_max is not None or text(p.salary_raw)
        case "posted_at":
            return p.posted_at is not None
        case _:
            return text(getattr(p, key))


# --- runs page ---------------------------------------------------------------------


@dataclass
class RunRow:
    run: Run
    platform: str
    identifier: str
    company_name: str | None

    @property
    def unchanged(self) -> int | None:
        if self.run.status in ("failed", "running"):
            return None
        return max(self.run.seen_count - self.run.new_count - self.run.changed_count, 0)

    @property
    def duration_s(self) -> float | None:
        if self.run.finished_at is None:
            return None
        return (self.run.finished_at - self.run.started_at).total_seconds()


@dataclass
class RunsPage:
    rows: list[RunRow]
    next_before: int | None
    status: str | None
    platform: str | None
    source_id: int | None
    platforms: list[str]


def runs_page(
    session: Session,
    *,
    status: str | None = None,
    platform: str | None = None,
    source_id: int | None = None,
    before: int | None = None,
    limit: int = 50,
) -> RunsPage:
    """Every run, newest first, paged by run id (keyset)."""
    src = aliased(Source)
    query = (
        select(Run, Platform.slug, src.identifier, src.company_name)
        .join(src, Run.source_id == src.id)
        .join(Platform, src.platform_id == Platform.id)
    )
    if status:
        query = query.where(Run.status == status)
    if platform:
        query = query.where(Platform.slug == platform)
    if source_id:
        query = query.where(Run.source_id == source_id)
    if before:
        query = query.where(Run.id < before)
    rows = session.execute(query.order_by(Run.id.desc()).limit(limit + 1)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    platforms = session.scalars(
        select(Platform.slug).join(Source).join(Run).distinct().order_by(Platform.slug)
    ).all()
    return RunsPage(
        rows=[RunRow(r, slug, ident, company) for r, slug, ident, company in rows],
        next_before=rows[-1][0].id if more and rows else None,
        status=status,
        platform=platform,
        source_id=source_id,
        platforms=list(platforms),
    )


# --- alerts page -------------------------------------------------------------------


@dataclass
class AlertRow:
    alert: Alert
    platform: str | None
    identifier: str | None


ALERT_FILTERS = ("unresolved", "open", "acknowledged", "resolved", "all")


def alerts_page(session: Session, status: str = "unresolved", limit: int = 200) -> list[AlertRow]:
    query = (
        select(Alert, Platform.slug, Source.identifier)
        .outerjoin(Source, Alert.source_id == Source.id)
        .outerjoin(Platform, Alert.platform_id == Platform.id)
        .order_by(Alert.updated_at.desc(), Alert.id.desc())
        .limit(limit)
    )
    if status == "unresolved":
        query = query.where(Alert.status != "resolved")
    elif status != "all":
        query = query.where(Alert.status == status)
    return [AlertRow(a, slug, ident) for a, slug, ident in session.execute(query).all()]


# --- duplicates page -----------------------------------------------------------------


@dataclass
class MergedGroup:
    job_id: int
    title: str
    company: str
    postings: list[tuple[str, str, str, str]]  # platform, source, title, location


@dataclass
class NearMiss:
    company: str
    title: str
    left: tuple[int, str, str, str]  # job id, platform:source, location, posting title
    right: tuple[int, str, str, str]
    reason: str


def duplicates_page(session: Session, limit: int = 100) -> tuple[list[MergedGroup], list[NearMiss]]:
    """Jobs with several postings, and same-company same-title pairs kept apart."""
    from indexer import dedupe

    merged_ids = session.scalars(
        select(Posting.job_id)
        .where(Posting.job_id.isnot(None))
        .group_by(Posting.job_id)
        .having(func.count() > 1)
        .order_by(func.count().desc(), Posting.job_id)
        .limit(limit)
    ).all()
    groups = []
    for job_id in merged_ids:
        rows = session.execute(
            select(Job.title, Company.name, Platform.slug, Source.identifier, Posting.title,
                   Posting.location)
            .join(Company, Company.id == Job.company_id)
            .join(Posting, Posting.job_id == Job.id)
            .join(Source, Source.id == Posting.source_id)
            .join(Platform, Platform.id == Source.platform_id)
            .where(Job.id == job_id)
        ).all()  # fmt: skip
        if rows:
            groups.append(MergedGroup(job_id, rows[0][0], rows[0][1], [tuple(r[2:]) for r in rows]))

    # Near misses: same company and normalised title in different jobs and sources.
    candidates = session.execute(
        select(Posting.job_id, Posting.source_id, Posting.title, Posting.location,
               Posting.locations, Company.name, Company.key, Platform.slug, Source.identifier)
        .join(Job, Job.id == Posting.job_id)
        .join(Company, Company.id == Job.company_id)
        .join(Source, Source.id == Posting.source_id)
        .join(Platform, Platform.id == Source.platform_id)
        .where(Posting.status == "open")
    ).all()  # fmt: skip
    by_title: dict[tuple[str, str], list] = {}
    for r in candidates:
        by_title.setdefault((r.key, dedupe.title_key(r.title)), []).append(r)
    misses = []
    for rows in by_title.values():
        if len({r.source_id for r in rows}) < 2:
            continue
        for i, a in enumerate(rows):
            for b in rows[i + 1 :]:
                if a.job_id == b.job_id or a.source_id == b.source_id:
                    continue
                places_a = dedupe.location_keys([a.location, *(a.locations or [])])
                places_b = dedupe.location_keys([b.location, *(b.locations or [])])
                reason = "different places" if not places_a & places_b else "descriptions differ"
                misses.append(
                    NearMiss(
                        a.name, a.title,
                        (a.job_id, f"{a.slug}:{a.identifier}", a.location, a.title),
                        (b.job_id, f"{b.slug}:{b.identifier}", b.location, b.title),
                        reason,
                    )
                )  # fmt: skip
                if len(misses) >= limit:
                    return groups, misses
    return groups, misses
