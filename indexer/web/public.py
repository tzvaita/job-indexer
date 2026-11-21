"""Public pages: job search and one job. No login; the dashboard lives under /dashboard.

Descriptions are shown as escaped plain text. The employer's HTML is not rendered,
because there is no sanitiser yet.
"""

from __future__ import annotations

from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from indexer.records import RemoteStatus
from indexer.search import InvalidCursor, SearchPage, SearchParams, job_detail, search_jobs
from indexer.web.routes import DbSession, templates

router = APIRouter(include_in_schema=False)
PAGE_SIZE = 20


@router.get("/", response_class=HTMLResponse)
def search_page(
    request: Request,
    session: DbSession,
    q: Annotated[str | None, Query(max_length=200)] = None,
    company: Annotated[str | None, Query(max_length=200)] = None,
    location: Annotated[str | None, Query(max_length=200)] = None,
    remote: Annotated[str | None, Query(max_length=16)] = None,
    cursor: Annotated[str | None, Query(max_length=1000)] = None,
) -> HTMLResponse:
    params = SearchParams(
        q=q or None,
        company=company or None,
        location=location or None,
        remote=RemoteStatus(remote) if remote in {r.value for r in RemoteStatus} else None,
    )
    error = None
    try:
        page = search_jobs(session, params, limit=PAGE_SIZE, cursor=cursor or None)
    except InvalidCursor:
        page, error = SearchPage([], None), "That page link has expired. Search again."
    query = {
        k: v
        for k, v in {
            "q": q,
            "company": company,
            "location": location,
            "remote": params.remote.value if params.remote else None,
        }.items()
        if v
    }
    next_query = urlencode({**query, "cursor": page.next_cursor}) if page.next_cursor else ""
    return templates.TemplateResponse(
        request,
        "search.html",
        {"params": params, "page": page, "next_query": next_query, "error": error},
    )


@router.get("/jobs/{job_id}", response_class=HTMLResponse)
def job_page(request: Request, session: DbSession, job_id: int) -> HTMLResponse:
    found = job_detail(session, job_id)
    if found is None:
        raise HTTPException(404, "no such job")
    job, company, sources = found
    primary = sources[0].posting if sources else None
    return templates.TemplateResponse(
        request,
        "job.html",
        {"job": job, "company": company, "sources": sources, "primary": primary},
    )
