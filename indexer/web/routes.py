"""Dashboard pages. Step 0 has the overview shell; step 2 fills it in."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from indexer.api.v1 import compute_stats
from indexer.db import get_session
from indexer.models import Platform, Source

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


@router.get("/", response_class=HTMLResponse)
def overview(request: Request, session: Annotated[Session, Depends(get_session)]) -> HTMLResponse:
    platforms = session.execute(
        select(Platform.slug, Platform.name, Platform.build_status, func.count(Source.id))
        .outerjoin(Source)
        .group_by(Platform.id)
        .order_by(Platform.slug)
    ).all()
    return templates.TemplateResponse(
        request,
        "overview.html",
        {"stats": compute_stats(session), "platforms": platforms},
    )
