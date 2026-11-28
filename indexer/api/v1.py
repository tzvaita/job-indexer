"""/v1 API (CLAUDE.md section 10). OpenAPI at /docs; written guide in docs/api.md.

Lists use cursor paging: pass `limit`, then `cursor` = the previous response's
`next_cursor` until it is null.

Every route is rate limited (`indexer.auth.api_access`): per API key, or per client IP
without one. Writes also need the admin token.
"""

from __future__ import annotations

import hmac
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from indexer.auth import api_access
from indexer.config import get_settings
from indexer.connectors import detect_source
from indexer.db import get_session
from indexer.models import Company, Job, Platform, Posting, Run, Source
from indexer.records import EmploymentType, RemoteStatus
from indexer.search import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    InvalidCursor,
    JobHit,
    SearchParams,
    decode_cursor,
    encode_cursor,
    job_detail,
    list_companies,
    search_jobs,
)
from indexer.sources import find_source, upsert_source

router = APIRouter(prefix="/v1", tags=["v1"], dependencies=[Depends(api_access)])
DbSession = Annotated[Session, Depends(get_session)]
Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT, description="Items per page")]
Cursor = Annotated[
    str | None, Query(description="`next_cursor` from the previous page; omit for the first")
]


# --- response models -------------------------------------------------------------


class SalaryOut(BaseModel):
    min: float | None
    max: float | None
    currency: str | None
    period: str | None


class CompanyRef(BaseModel):
    id: int
    name: str


class JobSummary(BaseModel):
    id: int
    title: str
    company: CompanyRef
    location: str
    locations: list[str]
    remote: RemoteStatus | None
    employment_type: EmploymentType | None
    salary: SalaryOut | None
    posted_at: datetime | None
    first_seen_at: datetime
    status: Literal["open", "closed"]
    closed_at: datetime | None
    source_url: str | None = Field(description="Listing page of the primary posting")
    apply_url: str | None = Field(description="Application page of the primary posting")
    platform: str | None = Field(description="Platform of the primary posting")
    score: float | None = Field(None, description="Relevance when `q` is given")


class JobList(BaseModel):
    items: list[JobSummary]
    next_cursor: str | None


class JobSourceOut(BaseModel):
    posting_id: int
    platform: str
    source: str
    source_url: str
    apply_url: str
    status: Literal["open", "closed"]
    first_seen_at: datetime
    last_seen_at: datetime
    closed_at: datetime | None


class JobDetail(JobSummary):
    description_text: str
    description_html: str = Field(
        description="As published by the employer. Not sanitised: clean it before rendering."
    )
    requisition_id: str | None
    sources: list[JobSourceOut] = Field(description="Every posting of this job, primary first")


class CompanyOut(BaseModel):
    id: int
    name: str
    open_jobs: int


class CompanyList(BaseModel):
    items: list[CompanyOut]
    next_cursor: str | None


class PlatformOut(BaseModel):
    slug: str
    name: str
    kind: str
    family: str
    build_status: str
    provides: dict[str, Any]
    sources: int


class SourceOut(BaseModel):
    id: int
    platform: str
    identifier: str
    company_name: str | None
    url: str | None
    active: bool
    next_run_at: datetime | None
    consecutive_failures: int
    open_postings: int
    last_run_status: str | None
    last_run_at: datetime | None


class SourceList(BaseModel):
    items: list[SourceOut]
    next_cursor: str | None


class SourceCreate(BaseModel):
    url: str = Field(max_length=2048, description="Career page or job board URL")
    company_name: str | None = Field(None, max_length=255)


class SourceCreated(BaseModel):
    created: bool
    source: SourceOut


class Stats(BaseModel):
    platforms: int
    sources: int
    open_postings: int
    open_jobs: int
    companies: int
    runs_24h: int


# --- jobs ------------------------------------------------------------------------


def _salary(job: Job) -> SalaryOut | None:
    if job.salary_min is None and job.salary_max is None:
        return None
    return SalaryOut(
        min=float(job.salary_min) if job.salary_min is not None else None,
        max=float(job.salary_max) if job.salary_max is not None else None,
        currency=job.salary_currency,
        period=job.salary_period,
    )


def _summary(hit: JobHit) -> JobSummary:
    job = hit.job
    return JobSummary(
        id=job.id,
        title=job.title,
        company=CompanyRef(id=job.company_id, name=hit.company_name),
        location=job.location,
        locations=job.locations,
        remote=job.remote,
        employment_type=job.employment_type,
        salary=_salary(job),
        posted_at=job.posted_at,
        first_seen_at=job.first_seen_at,
        status=job.status,
        closed_at=job.closed_at,
        source_url=hit.source_url,
        apply_url=hit.apply_url,
        platform=hit.platform,
        score=float(hit.rank) if hit.rank is not None else None,
    )


@router.get("/jobs", response_model=JobList)
def list_jobs(
    session: DbSession,
    q: Annotated[
        str | None,
        Query(max_length=200, description='Full text: words, "phrases", `or`, `-exclude`'),
    ] = None,
    company: Annotated[str | None, Query(max_length=200, description="Name contains")] = None,
    location: Annotated[str | None, Query(max_length=200, description="Location contains")] = None,
    remote: RemoteStatus | None = None,
    employment_type: EmploymentType | None = None,
    platform: Annotated[str | None, Query(max_length=64, description="Platform slug")] = None,
    posted_after: Annotated[
        date | None, Query(description="Posted on or after; jobs without a date are left out")
    ] = None,
    status_: Annotated[
        Literal["open", "closed", "all"], Query(alias="status", description="Default: open")
    ] = "open",
    limit: Limit = DEFAULT_LIMIT,
    cursor: Cursor = None,
) -> JobList:
    """Search jobs. Newest first, or by relevance when `q` is given."""
    params = SearchParams(
        q=q,
        company=company,
        location=location,
        remote=remote,
        employment_type=employment_type,
        platform=platform,
        posted_after=posted_after,
        status=status_,
    )
    try:
        page = search_jobs(session, params, limit=limit, cursor=cursor)
    except InvalidCursor as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    return JobList(items=[_summary(h) for h in page.hits], next_cursor=page.next_cursor)


@router.get("/jobs/{job_id}", response_model=JobDetail)
def get_job(session: DbSession, job_id: int) -> JobDetail:
    """One job with every posting (source and apply link) behind it."""
    found = job_detail(session, job_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no job {job_id}")
    job, company, sources = found
    primary = sources[0].posting if sources else None
    summary = _summary(
        JobHit(
            job=job,
            company_name=company.name,
            source_url=primary.source_url if primary else None,
            apply_url=primary.apply_url if primary else None,
            platform=sources[0].platform if sources else None,
            rank=None,
        )
    )
    return JobDetail(
        **summary.model_dump(),
        description_text=primary.description_text if primary else "",
        description_html=primary.description_html if primary else "",
        requisition_id=primary.requisition_id if primary else None,
        sources=[
            JobSourceOut(
                posting_id=s.posting.id,
                platform=s.platform,
                source=s.source_identifier,
                source_url=s.posting.source_url,
                apply_url=s.posting.apply_url,
                status=s.posting.status,
                first_seen_at=s.posting.first_seen_at,
                last_seen_at=s.posting.last_seen_at,
                closed_at=s.posting.closed_at,
            )
            for s in sources
        ],
    )


# --- companies, platforms, sources -------------------------------------------------


@router.get("/companies", response_model=CompanyList)
def companies(
    session: DbSession,
    q: Annotated[str | None, Query(max_length=200, description="Name contains")] = None,
    limit: Limit = DEFAULT_LIMIT,
    cursor: Cursor = None,
) -> CompanyList:
    """Companies by name, with how many open jobs each has."""
    try:
        items, next_cursor = list_companies(session, q=q, limit=limit, cursor=cursor)
    except InvalidCursor as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    return CompanyList(
        items=[CompanyOut(id=c.id, name=c.name, open_jobs=c.open_jobs) for c in items],
        next_cursor=next_cursor,
    )


@router.get("/platforms", response_model=list[PlatformOut])
def list_platforms(session: DbSession) -> list[PlatformOut]:
    """All 78 platforms with build status and source counts."""
    counts = (
        select(Source.platform_id, func.count().label("n")).group_by(Source.platform_id).subquery()
    )
    rows = session.execute(
        select(Platform, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.platform_id == Platform.id)
        .order_by(Platform.slug)
    ).all()
    return [
        PlatformOut(
            slug=p.slug,
            name=p.name,
            kind=p.kind,
            family=p.family,
            build_status=p.build_status,
            provides=p.provides,
            sources=n,
        )
        for p, n in rows
    ]


def _source_rows(session: Session, where: Any, limit: int) -> list[SourceOut]:
    latest = (
        select(Run.source_id, func.max(Run.id).label("run_id")).group_by(Run.source_id).subquery()
    )
    open_counts = (
        select(Posting.source_id, func.count().label("n"))
        .where(Posting.status == "open")
        .group_by(Posting.source_id)
        .subquery()
    )
    rows = session.execute(
        select(Source, Platform.slug, Run.status, Run.started_at, open_counts.c.n)
        .join(Platform, Platform.id == Source.platform_id)
        .outerjoin(latest, latest.c.source_id == Source.id)
        .outerjoin(Run, Run.id == latest.c.run_id)
        .outerjoin(open_counts, open_counts.c.source_id == Source.id)
        .where(where)
        .order_by(Source.id)
        .limit(limit)
    ).all()
    return [
        SourceOut(
            id=s.id,
            platform=slug,
            identifier=s.identifier,
            company_name=s.company_name,
            url=s.url,
            active=s.active,
            next_run_at=s.next_run_at,
            consecutive_failures=s.consecutive_failures,
            open_postings=n or 0,
            last_run_status=run_status,
            last_run_at=run_at,
        )
        for s, slug, run_status, run_at, n in rows
    ]


@router.get("/sources", response_model=SourceList)
def list_sources(
    session: DbSession,
    platform: Annotated[str | None, Query(max_length=64)] = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> SourceList:
    """Sources (employers and boards) with their latest run, ordered by id."""
    fingerprint = f"sources:{platform or ''}"
    where = Source.id > 0
    if cursor:
        try:
            _, _, last_id = decode_cursor(cursor, fingerprint)
        except InvalidCursor as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
        where = Source.id > last_id
    if platform:
        where = where & (Platform.slug == platform)
    items = _source_rows(session, where, limit + 1)
    more = len(items) > limit
    items = items[:limit]
    next_cursor = encode_cursor("source", items[-1].id, items[-1].id, fingerprint) if more else None
    return SourceList(items=items, next_cursor=next_cursor)


def require_admin(authorization: Annotated[str | None, Header()] = None) -> None:
    token = get_settings().admin_token
    if not token:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "writes are disabled: INDEXER_ADMIN_TOKEN is not set"
        )
    given = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(given.encode(), token.encode()):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "missing or wrong admin token",
            headers={"WWW-Authenticate": "Bearer"},
        )


@router.post(
    "/sources",
    response_model=SourceCreated,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin)],
    responses={200: {"description": "Already a source"}, 422: {"description": "Not recognised"}},
)
def add_source(body: SourceCreate, session: DbSession, response: Response) -> SourceCreated:
    """Add a career page or board by URL; the platform is detected from the URL.

    Detection is by URL pattern only, so the URL is never fetched. (Recognising custom
    domains will fetch it; that must block internal addresses and limit redirects.)
    The new source is due at once and runs on the worker's next minute.
    """
    url = body.url.strip()
    if not url.lower().startswith(("http://", "https://")):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "url must be http(s)")
    ref = detect_source(url)
    if ref is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "no connector recognises this URL yet"
        )
    existing = find_source(session, ref.platform, ref.identifier)
    source_id = upsert_source(session, ref, company_name=body.company_name, url=url)
    session.flush()
    [out] = _source_rows(session, Source.id == source_id, 1)
    if existing is not None:
        response.status_code = status.HTTP_200_OK
    return SourceCreated(created=existing is None, source=out)


# --- stats -------------------------------------------------------------------------


def compute_stats(session: Session) -> Stats:
    since = datetime.now(UTC) - timedelta(hours=24)

    def count(query: Any) -> int:
        return session.scalar(query) or 0

    return Stats(
        platforms=count(select(func.count()).select_from(Platform)),
        sources=count(select(func.count()).select_from(Source)),
        open_postings=count(
            select(func.count()).select_from(Posting).where(Posting.status == "open")
        ),
        open_jobs=count(select(func.count()).select_from(Job).where(Job.status == "open")),
        companies=count(select(func.count()).select_from(Company)),
        runs_24h=count(select(func.count()).select_from(Run).where(Run.started_at >= since)),
    )


@router.get("/stats", response_model=Stats)
def stats(session: DbSession) -> Stats:
    """Totals."""
    return compute_stats(session)
