"""Shared fixtures.

Database tests are skipped unless DATABASE_URL points at a reachable Postgres
(CI sets it; locally `docker compose up -d db` and export the URL from .env.example).
Each test gets a throwaway schema, so existing data is never touched.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parent.parent
DATABASE_URL = os.environ.get("DATABASE_URL")


def alembic_config():
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    return cfg


@pytest.fixture
def schema_url(monkeypatch: pytest.MonkeyPatch):
    """An empty schema; DATABASE_URL points at it for the duration of the test."""
    if not DATABASE_URL:
        pytest.skip("DATABASE_URL not set")
    schema = f"test_{uuid.uuid4().hex[:8]}"
    engine = create_engine(DATABASE_URL)
    try:
        with engine.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    except Exception as exc:  # database not reachable
        pytest.skip(f"database unavailable: {exc}")
    sep = "&" if "?" in DATABASE_URL else "?"
    url = f"{DATABASE_URL}{sep}options=-csearch_path%3D{schema}"
    monkeypatch.setenv("DATABASE_URL", url)
    from indexer.db import get_engine

    get_engine.cache_clear()
    yield url
    get_engine().dispose()
    get_engine.cache_clear()
    with engine.begin() as conn:
        conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    engine.dispose()


@pytest.fixture
def db(schema_url: str) -> str:
    """A schema migrated to head."""
    from alembic import command

    command.upgrade(alembic_config(), "heads")  # ours and procrastinate's branch
    return schema_url
