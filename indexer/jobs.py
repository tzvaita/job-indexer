"""Jobs: the canonical openings search returns (CLAUDE.md sections 5 and 9).

Postings that are the same opening (dedupe.py) share one job; every other posting has
its own. A job's fields come from its primary posting: open before closed, employer ATS
before job board, most recently seen first. A job is open while any of its postings is
open, and keeps every posting's source and apply link.

The pipeline calls `sync_jobs` with every posting a run created, changed, closed or
reopened. `indexer reindex-jobs` rebuilds all of them.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from indexer import dedupe
from indexer.models import Company, Job, Platform, Posting, Source
from indexer.normalise import company_key

# Description characters that go into the search index; the rest adds little.
DESCRIPTION_INDEX_CHARS = 20_000

_REFRESH = text(
    """
    WITH primary_posting AS (
        SELECT DISTINCT ON (p.job_id) p.*
        FROM postings p
        JOIN sources s ON s.id = p.source_id
        JOIN platforms pl ON pl.id = s.platform_id
        WHERE p.job_id = ANY(:job_ids)
        ORDER BY p.job_id, (p.status = 'open') DESC, (pl.kind = 'ats') DESC,
                 p.last_seen_at DESC, p.id
    ),
    agg AS (
        SELECT job_id,
               bool_or(status = 'open') AS any_open,
               min(first_seen_at) AS first_seen_at,
               max(closed_at) AS closed_at
        FROM postings
        WHERE job_id = ANY(:job_ids)
        GROUP BY job_id
    ),
    loc AS (
        SELECT pp.job_id,
               coalesce(string_agg(l.value, ' '), '') AS all_locations
        FROM primary_posting pp
        LEFT JOIN LATERAL jsonb_array_elements_text(pp.locations) AS l(value) ON true
        GROUP BY pp.job_id
    )
    UPDATE jobs j SET
        primary_posting_id = pp.id,
        title = pp.title,
        location = pp.location,
        locations = pp.locations,
        location_search = lower(pp.location || ' ' || loc.all_locations),
        remote = pp.remote,
        employment_type = pp.employment_type,
        salary_min = pp.salary_min,
        salary_max = pp.salary_max,
        salary_currency = pp.salary_currency,
        salary_period = pp.salary_period,
        posted_at = pp.posted_at,
        first_seen_at = agg.first_seen_at,
        sort_at = coalesce(pp.posted_at, agg.first_seen_at),
        status = CASE WHEN agg.any_open THEN 'open' ELSE 'closed' END,
        closed_at = CASE WHEN agg.any_open THEN NULL ELSE agg.closed_at END,
        search_vector =
            setweight(to_tsvector('english', pp.title), 'A')
            || setweight(to_tsvector('simple', c.name), 'A')
            || setweight(to_tsvector('simple', pp.location || ' ' || loc.all_locations), 'B')
            || setweight(to_tsvector('english', left(pp.description_text, :desc_chars)), 'D'),
        updated_at = now()
    FROM primary_posting pp
    JOIN agg ON agg.job_id = pp.job_id
    JOIN loc ON loc.job_id = pp.job_id
    JOIN jobs j2 ON j2.id = pp.job_id
    JOIN companies c ON c.id = j2.company_id
    WHERE j.id = pp.job_id
    """
)


def ensure_company(session: Session, name: str) -> int:
    """The company row for this name (matched by normalised key); created if new."""
    key = company_key(name)
    created = session.scalar(
        insert(Company)
        .values(name=name.strip(), key=key)
        .on_conflict_do_nothing(index_elements=["key"])
        .returning(Company.id)
    )
    if created is not None:
        return created
    return session.scalar(select(Company.id).where(Company.key == key))


def sync_jobs(session: Session, posting_ids: Iterable[int], *, rematch: bool = True) -> int:
    """Put postings into jobs (deduplicating them), then refresh those jobs.

    With `rematch`, each posting is matched against the other postings of its company
    and any posting with the same apply URL (dedupe.py), and every matching group
    shares one job. Without it (closures), postings keep their jobs and only the
    jobs' fields are refreshed. Returns the number of jobs refreshed.
    """
    ids = sorted(set(posting_ids))
    if not ids:
        return 0
    session.flush()
    touched_jobs: set[int] = set()
    if rematch:
        touched_jobs |= _assign(session, ids)
    touched_jobs |= set(
        session.scalars(select(Posting.job_id).where(Posting.id.in_(ids))).all()
    ) - {None}
    alive = set(session.scalars(select(Job.id).where(Job.id.in_(touched_jobs))).all())
    refresh_jobs(session, sorted(alive))
    return len(alive)


_POOL_COLUMNS = (
    Platform.slug,
    Posting.id,
    Posting.source_id,
    Posting.job_id,
    Posting.company,
    Posting.title,
    Posting.location,
    Posting.locations,
    Posting.apply_url,
    Posting.requisition_id,
)


def _pool_query():  # noqa: ANN202
    return (
        select(*_POOL_COLUMNS)
        .join(Source, Source.id == Posting.source_id)
        .join(Platform, Platform.id == Source.platform_id)
    )


def _assign(session: Session, ids: list[int]) -> set[int]:
    """Cluster the given postings with their possible duplicates; returns jobs touched."""
    touched = session.execute(_pool_query().where(Posting.id.in_(ids))).all()
    companies = {company_key(r.company) for r in touched}
    company_ids = {
        k: ensure_company(session, next(r.company for r in touched if company_key(r.company) == k))
        for k in companies
    }
    # The pool: every posting of these companies (through their jobs) plus every posting
    # sharing an apply URL with a touched one.
    pool_rows = session.execute(
        _pool_query()
        .join(Job, Job.id == Posting.job_id)
        .where(Job.company_id.in_(company_ids.values()))
    ).all()
    urls = {r.apply_url for r in touched if r.apply_url}
    if urls:
        pool_rows += session.execute(_pool_query().where(Posting.apply_url.in_(urls))).all()
    rows = {r.id: r for r in [*pool_rows, *touched]}
    unique_url, unique_req = _unique_within_source(session, {r.source_id for r in rows.values()})

    # Descriptions only where the content rule could apply: same company and title.
    wanted_titles = {(company_key(r.company), dedupe.title_key(r.title)) for r in touched}
    need_text = [
        r.id for r in rows.values()
        if (company_key(r.company), dedupe.title_key(r.title)) in wanted_titles
    ]  # fmt: skip
    texts = dict(
        session.execute(
            select(Posting.id, Posting.description_text).where(Posting.id.in_(need_text))
        ).all()
    ) if need_text else {}  # fmt: skip

    candidates = [
        dedupe.Candidate.build(
            r.id,
            r.source_id,
            platform=r.slug,
            company=r.company,
            title=r.title,
            locations=[r.location, *(r.locations or [])],
            apply_url=r.apply_url,
            requisition_id=r.requisition_id,
            description_text=texts.get(r.id, ""),
            apply_url_unique=(r.source_id, r.apply_url) in unique_url,
            requisition_unique=(r.source_id, r.requisition_id) in unique_req,
        )
        for r in rows.values()
    ]
    touched_ids = set(ids)
    groups = [g for g in dedupe.cluster(candidates) if any(c.key in touched_ids for c in g)]

    # Each group gets one job: the oldest job any member already has, unless an older
    # group claimed it (a split), in which case the group gets a new job.
    # A job that also holds postings outside every processed group (an unchanged former
    # partner) stays with whichever side has its oldest posting: that's how a posting
    # that stopped matching splits off.
    changed_jobs: set[int] = set()
    claimed: set[int] = set()
    assignments: dict[int, int | None] = {}
    in_groups = {c.key for g in groups for c in g}
    members: dict[int, list[int]] = {}
    for r in rows.values():
        if r.job_id:
            members.setdefault(r.job_id, []).append(r.id)
    for group in sorted(groups, key=lambda g: min(c.key for c in g)):
        keys = {c.key for c in group}
        target = None
        for job_id in sorted({rows[k].job_id for k in keys if rows[k].job_id} - claimed):
            left_behind = [pid for pid in members[job_id] if pid not in in_groups]
            if left_behind and min(left_behind) < min(keys):
                continue  # the postings staying put are older: they keep this job
            target = job_id
            break
        if target is not None:
            claimed.add(target)
        for key in keys:
            assignments[key] = target
    new_groups = {id(g): g for g in groups if assignments[g[0].key] is None}
    for group in new_groups.values():
        first = rows[group[0].key]
        job_id = session.scalar(
            insert(Job)
            .values(company_id=company_ids.get(company_key(first.company))
                    or ensure_company(session, first.company))
            .returning(Job.id)
        )  # fmt: skip
        for c in group:
            assignments[c.key] = job_id
    moves = [
        {"id": pid, "job_id": job_id}
        for pid, job_id in assignments.items()
        if rows[pid].job_id != job_id
    ]
    if moves:
        session.execute(update(Posting), moves)
        changed_jobs |= {m["job_id"] for m in moves}
        changed_jobs |= {rows[m["id"]].job_id for m in moves if rows[m["id"]].job_id}
        for m in moves:  # loaded objects must reload job_id when read
            loaded = session.identity_map.get(session.identity_key(Posting, m["id"]))
            if loaded is not None:
                session.expire(loaded, ["job_id"])
    session.flush()
    # Jobs a merge emptied are removed (their ids disappear from the API).
    emptied = [
        j for j in changed_jobs
        if not session.scalar(select(Posting.id).where(Posting.job_id == j).limit(1))
    ]  # fmt: skip
    if emptied:
        session.execute(delete(Job).where(Job.id.in_(emptied)))
    return changed_jobs - set(emptied) | {a for a in assignments.values() if a}


def _unique_within_source(
    session: Session, source_ids: set[int]
) -> tuple[set[tuple[int, str]], set[tuple[int, str]]]:
    """(source, apply_url) and (source, requisition_id) pairs that occur once."""
    if not source_ids:
        return set(), set()
    urls = session.execute(
        select(Posting.source_id, Posting.apply_url)
        .where(Posting.source_id.in_(source_ids))
        .group_by(Posting.source_id, Posting.apply_url)
        .having(func.count() == 1)
    ).all()
    reqs = session.execute(
        select(Posting.source_id, Posting.requisition_id)
        .where(Posting.source_id.in_(source_ids), Posting.requisition_id.isnot(None))
        .group_by(Posting.source_id, Posting.requisition_id)
        .having(func.count() == 1)
    ).all()
    return {tuple(r) for r in urls}, {tuple(r) for r in reqs}


def refresh_jobs(session: Session, job_ids: list[int]) -> None:
    if job_ids:
        session.execute(_REFRESH, {"job_ids": job_ids, "desc_chars": DESCRIPTION_INDEX_CHARS})


def reindex_all(session: Session, batch: int = 1000) -> int:
    """Create missing jobs and refresh every job. Returns postings processed."""
    total = 0
    last = 0
    while True:
        ids = session.scalars(
            select(Posting.id).where(Posting.id > last).order_by(Posting.id).limit(batch)
        ).all()
        if not ids:
            return total
        sync_jobs(session, ids)
        total += len(ids)
        last = ids[-1]
