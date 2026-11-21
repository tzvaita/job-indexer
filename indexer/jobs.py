"""Jobs: the canonical openings search returns (CLAUDE.md sections 5 and 9).

Until deduplication (step 6), every posting gets its own job. A job's fields come from
its primary posting: open before closed, employer ATS before job board, most recently
seen first. A job is open while any of its postings is open.

The pipeline calls `sync_jobs` with every posting a run created, changed, closed or
reopened. `indexer reindex-jobs` rebuilds all of them.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from indexer.models import Company, Job, Posting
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


def sync_jobs(session: Session, posting_ids: Iterable[int]) -> int:
    """Give each posting a job if it has none, then refresh those jobs. Returns jobs touched."""
    ids = sorted(set(posting_ids))
    if not ids:
        return 0
    session.flush()
    unassigned = session.execute(
        select(Posting.id, Posting.company).where(Posting.id.in_(ids), Posting.job_id.is_(None))
    ).all()
    if unassigned:
        companies: dict[str, int] = {}
        for _, company in unassigned:
            if company not in companies:
                companies[company] = ensure_company(session, company)
        new_job_ids = session.scalars(
            insert(Job).returning(Job.id, sort_by_parameter_order=True),
            [{"company_id": companies[company]} for _, company in unassigned],
        ).all()
        session.execute(
            update(Posting),
            [
                {"id": posting_id, "job_id": job_id}
                for (posting_id, _), job_id in zip(unassigned, new_job_ids, strict=True)
            ],
        )
        # The bulk update bypasses loaded objects; make them reload job_id when read.
        for posting_id, _ in unassigned:
            loaded = session.identity_map.get(session.identity_key(Posting, posting_id))
            if loaded is not None:
                session.expire(loaded, ["job_id"])
    job_ids = sorted(
        set(session.scalars(select(Posting.job_id).where(Posting.id.in_(ids))).all()) - {None}
    )
    refresh_jobs(session, job_ids)
    return len(job_ids)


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
