"""/v1 routes. Step 0 serves platforms, sources and stats; search arrives in step 4."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from indexer.db import get_session
from indexer.models import Platform, Posting, Run, Source

router = APIRouter(prefix="/v1", tags=["v1"])
DbSession = Annotated[Session, Depends(get_session)]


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


class Stats(BaseModel):
    platforms: int
    sources: int
    open_postings: int
    runs_24h: int


@router.get("/platforms", response_model=list[PlatformOut])
def list_platforms(session: DbSession) -> list[PlatformOut]:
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


@router.get("/sources", response_model=list[SourceOut])
def list_sources(session: DbSession) -> list[SourceOut]:
    rows = session.execute(
        select(Source, Platform.slug).join(Platform).order_by(Platform.slug, Source.identifier)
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
        )
        for s, slug in rows
    ]


def compute_stats(session: Session) -> Stats:
    since = datetime.now(UTC) - timedelta(hours=24)
    return Stats(
        platforms=session.scalar(select(func.count()).select_from(Platform)) or 0,
        sources=session.scalar(select(func.count()).select_from(Source)) or 0,
        open_postings=session.scalar(
            select(func.count()).select_from(Posting).where(Posting.status == "open")
        )
        or 0,
        runs_24h=session.scalar(
            select(func.count()).select_from(Run).where(Run.started_at >= since)
        )
        or 0,
    )


@router.get("/stats", response_model=Stats)
def stats(session: DbSession) -> Stats:
    return compute_stats(session)
