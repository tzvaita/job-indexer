"""Job search shared by the API (`GET /v1/jobs`) and the public search page.

- `q` is full text over title and company (weight A), locations (B) and description (D),
  in Postgres `websearch_to_tsquery` syntax: words, "quoted phrases", `or`, `-word`.
  English stemming, so "engineers" finds "engineer".
- `company` and `location` are case-insensitive substring filters (trigram indexes).
- Results are newest first (posted date, else first seen), or by relevance when `q` is
  given. Paging is keyset-based: the cursor carries the last row's sort key and id, so
  pages stay consistent while new jobs arrive.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import Numeric, cast, exists, func, select, tuple_
from sqlalchemy.orm import Session, aliased

from indexer.models import Company, Job, Platform, Posting, Source
from indexer.normalise import company_key
from indexer.records import EmploymentType, RemoteStatus

DEFAULT_LIMIT = 20
MAX_LIMIT = 100
StatusFilter = Literal["open", "closed", "all"]


class InvalidCursor(ValueError):
    """The cursor is malformed or belongs to a different query."""


@dataclass(frozen=True)
class SearchParams:
    q: str | None = None
    company: str | None = None
    location: str | None = None
    remote: RemoteStatus | None = None
    employment_type: EmploymentType | None = None
    platform: str | None = None
    posted_after: date | None = None
    status: StatusFilter = "open"

    def fingerprint(self) -> str:
        """Short hash of the filters, so a cursor can't be reused with other filters."""
        data = {k: (str(v) if v is not None else None) for k, v in asdict(self).items()}
        blob = json.dumps(data, sort_keys=True).encode()
        return hashlib.sha256(blob).hexdigest()[:12]


@dataclass
class JobHit:
    job: Job
    company_name: str
    source_url: str | None
    apply_url: str | None
    platform: str | None
    rank: Decimal | None


@dataclass
class SearchPage:
    hits: list[JobHit]
    next_cursor: str | None


# `-word` or `-"a phrase"` in websearch syntax. ts_rank scores any query containing a NOT
# as about zero, so relevance is computed from the query without them.
_EXCLUSION = re.compile(r'(?:^|\s)-(?:"[^"]*"|\S+)')


def rank_query_text(q: str) -> str:
    return _EXCLUSION.sub(" ", q).strip()


def _like(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def encode_cursor(mode: str, key: Any, job_id: int, fingerprint: str) -> str:
    raw = json.dumps({"m": mode, "k": str(key), "i": job_id, "f": fingerprint})
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str, fingerprint: str) -> tuple[str, str, int]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
        mode, key, job_id, fp = data["m"], data["k"], int(data["i"]), data["f"]
    except (ValueError, KeyError, TypeError) as exc:
        raise InvalidCursor("malformed cursor") from exc
    if fp != fingerprint:
        raise InvalidCursor("cursor belongs to a different search; start again without it")
    return mode, key, job_id


def search_jobs(
    session: Session,
    params: SearchParams,
    *,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> SearchPage:
    limit = max(1, min(limit, MAX_LIMIT))
    # Aliases: the primary posting shown with each hit, kept apart from the postings
    # the platform filter looks through.
    primary, primary_source, primary_platform = aliased(Posting), aliased(Source), aliased(Platform)
    query = (
        select(Job, Company.name, primary.source_url, primary.apply_url, primary_platform.slug)
        .join(Company, Company.id == Job.company_id)
        .outerjoin(primary, primary.id == Job.primary_posting_id)
        .outerjoin(primary_source, primary_source.id == primary.source_id)
        .outerjoin(primary_platform, primary_platform.id == primary_source.platform_id)
    )

    if params.status != "all":
        query = query.where(Job.status == params.status)
    if params.company:
        query = query.where(Company.key.like(_like(company_key(params.company))))
    if params.location and params.location.strip():
        query = query.where(Job.location_search.like(_like(params.location.strip().lower())))
    if params.remote:
        query = query.where(Job.remote == params.remote.value)
    if params.employment_type:
        query = query.where(Job.employment_type == params.employment_type.value)
    if params.posted_after:
        query = query.where(Job.posted_at >= params.posted_after)
    if params.platform:
        on_platform = (
            select(Posting.id)
            .join(Source, Source.id == Posting.source_id)
            .join(Platform, Platform.id == Source.platform_id)
            .where(Posting.job_id == Job.id, Platform.slug == params.platform)
        )
        query = query.where(exists(on_platform))

    q = (params.q or "").strip()
    fingerprint = params.fingerprint()
    if q:
        tsquery = func.websearch_to_tsquery("english", q)
        positive = rank_query_text(q)
        rank_query = func.websearch_to_tsquery("english", positive) if positive else tsquery
        rank = func.round(cast(func.ts_rank(Job.search_vector, rank_query), Numeric), 6)
        query = query.add_columns(rank).where(Job.search_vector.op("@@")(tsquery))
        mode, sort_key = "rank", rank
    else:
        query = query.add_columns(None)
        mode, sort_key = "date", Job.sort_at

    if cursor:
        c_mode, c_key, c_id = decode_cursor(cursor, fingerprint)
        if c_mode != mode:
            raise InvalidCursor("cursor belongs to a different search; start again without it")
        try:
            key_value: Any = Decimal(c_key) if mode == "rank" else datetime.fromisoformat(c_key)
        except ValueError as exc:
            raise InvalidCursor("malformed cursor") from exc
        query = query.where(tuple_(sort_key, Job.id) < tuple_(key_value, c_id))

    rows = session.execute(query.order_by(sort_key.desc(), Job.id.desc()).limit(limit + 1)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    hits = [
        JobHit(job, company, source_url, apply_url, slug, rank_value)
        for job, company, source_url, apply_url, slug, rank_value in rows
    ]
    next_cursor = None
    if more and hits:
        last = hits[-1]
        key = last.rank if mode == "rank" else last.job.sort_at.isoformat()
        next_cursor = encode_cursor(mode, key, last.job.id, fingerprint)
    return SearchPage(hits, next_cursor)


@dataclass
class JobSource:
    posting: Posting
    platform: str
    source_identifier: str


def job_detail(session: Session, job_id: int) -> tuple[Job, Company, list[JobSource]] | None:
    """One job, its company and every posting behind it (primary first)."""
    row = session.execute(
        select(Job, Company).join(Company, Company.id == Job.company_id).where(Job.id == job_id)
    ).first()
    if row is None:
        return None
    job, company = row
    postings = session.execute(
        select(Posting, Platform.slug, Source.identifier)
        .join(Source, Source.id == Posting.source_id)
        .join(Platform, Platform.id == Source.platform_id)
        .where(Posting.job_id == job_id)
        .order_by((Posting.id == job.primary_posting_id).desc(), Posting.id)
    ).all()
    return job, company, [JobSource(p, slug, ident) for p, slug, ident in postings]


@dataclass
class CompanyCount:
    id: int
    name: str
    open_jobs: int


def list_companies(
    session: Session,
    *,
    q: str | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> tuple[list[CompanyCount], str | None]:
    """Companies by name, with open-job counts. Keyset paging on (key, id)."""
    limit = max(1, min(limit, MAX_LIMIT))
    fingerprint = hashlib.sha256(json.dumps({"q": q}).encode()).hexdigest()[:12]
    open_jobs = (
        select(Job.company_id, func.count().label("n"))
        .where(Job.status == "open")
        .group_by(Job.company_id)
        .subquery()
    )
    query = select(Company, func.coalesce(open_jobs.c.n, 0)).outerjoin(
        open_jobs, open_jobs.c.company_id == Company.id
    )
    if q and q.strip():
        query = query.where(Company.key.like(_like(company_key(q))))
    if cursor:
        _, key, company_id = decode_cursor(cursor, fingerprint)
        query = query.where(tuple_(Company.key, Company.id) > tuple_(key, company_id))
    rows = session.execute(query.order_by(Company.key, Company.id).limit(limit + 1)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    items = [CompanyCount(c.id, c.name, n) for c, n in rows]
    next_cursor = None
    if more and rows:
        last = rows[-1][0]
        next_cursor = encode_cursor("company", last.key, last.id, fingerprint)
    return items, next_cursor


__all__ = [
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "CompanyCount",
    "InvalidCursor",
    "JobHit",
    "SearchPage",
    "SearchParams",
    "job_detail",
    "list_companies",
    "search_jobs",
]
