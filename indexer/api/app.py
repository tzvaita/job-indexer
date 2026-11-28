"""FastAPI application: /v1 API (OpenAPI at /docs) and the dashboard."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from indexer.api import v1
from indexer.db import get_session
from indexer.web import login as login_routes
from indexer.web import public as public_routes
from indexer.web import routes as web_routes

app = FastAPI(
    title="Job Indexer API",
    version="0.1.0",
    description="Job listings indexed from ATS and job board platforms.",
)
app.include_router(v1.router)
app.include_router(login_routes.router)  # before the dashboard: it needs no login
app.include_router(web_routes.router)
app.include_router(public_routes.router)


@app.get("/health", tags=["meta"])
def health(session: Annotated[Session, Depends(get_session)]) -> dict[str, str]:
    session.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
