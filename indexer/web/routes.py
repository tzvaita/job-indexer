"""Dashboard pages: overview, field coverage, platform, runs.

Server-rendered with Jinja; no JavaScript yet. Every page needs the dashboard login
(`indexer.auth.require_login`; the login form is in `indexer.web.login`).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from indexer.auth import require_login
from indexer.db import get_session
from indexer.web import dashboard

router = APIRouter(
    prefix="/dashboard", include_in_schema=False, dependencies=[Depends(require_login)]
)
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
DbSession = Annotated[Session, Depends(get_session)]


# --- template filters ---------------------------------------------------------------


def _num(value: int | float | None) -> str:
    return "–" if value is None else f"{value:,}"


def _pct(value: float | None, digits: int = 0) -> str:
    if value is None:
        return "–"
    shown = f"{value * 100:.{digits}f}"
    # Never round a gap away: 99.6% is not 100%, and 0.4% is not 0%.
    if value < 1 and shown == f"{100:.{digits}f}":
        return f">{99.9 if digits else 99}%"
    if value > 0 and float(shown) == 0:
        return f"<{0.1 if digits else 1}%"
    return f"{shown}%"


def _ago(value: datetime | None) -> str:
    if value is None:
        return "never"
    seconds = (datetime.now(UTC) - value).total_seconds()
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{int(seconds // size)}{unit} ago"
    return "just now"


def _utc(value: datetime | None) -> str:
    return "–" if value is None else value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _duration(seconds: float | None) -> str:
    if seconds is None:
        return "–"
    if seconds < 60:
        return f"{seconds:.1f}s"
    return f"{int(seconds // 60)}m {int(seconds % 60)}s"


def _bytes(value: int | None) -> str:
    if value is None:
        return "–"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{value} B"


def _salary(job: object) -> str:
    lo, hi = getattr(job, "salary_min", None), getattr(job, "salary_max", None)
    if lo is None and hi is None:
        return ""
    amounts = " – ".join(f"{v:,.0f}" for v in (lo, hi) if v is not None)
    if lo is not None and hi is not None and lo == hi:
        amounts = f"{lo:,.0f}"
    currency = getattr(job, "salary_currency", None) or ""
    period = getattr(job, "salary_period", None)
    return f"{amounts} {currency}".strip() + (f" per {period}" if period else "")


def _interval(seconds: int) -> str:
    hours = seconds / 3600
    return f"{hours:g}h" if hours >= 1 else f"{seconds // 60}m"


templates.env.filters.update(
    num=_num,
    pct=_pct,
    ago=_ago,
    utc=_utc,
    duration=_duration,
    bytes=_bytes,
    interval=_interval,
    salary=_salary,
)
templates.env.globals.update(FIELDS=dashboard.FIELDS)


# --- pages -------------------------------------------------------------------------


@router.get("/", response_class=HTMLResponse)
def overview(request: Request, session: DbSession) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "overview.html", {"o": dashboard.overview(session), "page": "overview"}
    )


@router.get("/checklist", response_class=HTMLResponse)
def checklist_page(request: Request, session: DbSession) -> HTMLResponse:
    from indexer.checklist import checklist

    return templates.TemplateResponse(
        request, "checklist.html", {"rows": checklist(session), "page": "checklist"}
    )


@router.get("/checklist.md", response_class=PlainTextResponse)
def checklist_markdown(session: DbSession) -> PlainTextResponse:
    from datetime import UTC, datetime

    from indexer.checklist import checklist, markdown

    return PlainTextResponse(
        markdown(checklist(session), datetime.now(UTC)), media_type="text/markdown"
    )


@router.get("/coverage", response_class=HTMLResponse)
def coverage(request: Request, session: DbSession) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "coverage.html",
        {"rows": dashboard.coverage_matrix(session), "page": "coverage"},
    )


@router.get("/platforms/{slug}", response_class=HTMLResponse)
def platform(
    request: Request,
    session: DbSession,
    slug: str,
    missing: Annotated[str | None, Query()] = None,
) -> HTMLResponse:
    if missing and missing not in dashboard.FIELDS_BY_KEY:
        raise HTTPException(400, f"unknown field {missing!r}")
    page = dashboard.platform_page(session, slug, missing=missing)
    if page is None:
        raise HTTPException(404, f"no platform {slug!r}")
    return templates.TemplateResponse(request, "platform.html", {"p": page, "page": "platform"})


@router.get("/alerts", response_class=HTMLResponse)
def alerts(
    request: Request,
    session: DbSession,
    status: Annotated[str, Query()] = "unresolved",
) -> HTMLResponse:
    if status not in dashboard.ALERT_FILTERS:
        raise HTTPException(400, f"unknown status {status!r}")
    return templates.TemplateResponse(
        request,
        "alerts.html",
        {
            "rows": dashboard.alerts_page(session, status),
            "status": status,
            "page": "alerts",
            "filters": dashboard.ALERT_FILTERS,
        },
    )


@router.get("/duplicates", response_class=HTMLResponse)
def duplicates(request: Request, session: DbSession) -> HTMLResponse:
    groups, misses = dashboard.duplicates_page(session)
    return templates.TemplateResponse(
        request, "duplicates.html", {"groups": groups, "misses": misses, "page": "duplicates"}
    )


@router.get("/runs", response_class=HTMLResponse)
def runs(
    request: Request,
    session: DbSession,
    status: Annotated[str | None, Query()] = None,
    platform: Annotated[str | None, Query()] = None,
    source: Annotated[int | None, Query()] = None,
    before: Annotated[int | None, Query()] = None,
) -> HTMLResponse:
    page = dashboard.runs_page(
        session,
        status=status or None,
        platform=platform or None,
        source_id=source,
        before=before,
    )
    return templates.TemplateResponse(request, "runs.html", {"r": page, "page": "runs"})
