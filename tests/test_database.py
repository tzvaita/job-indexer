"""Migrations, seeding and the empty API against a real Postgres."""

from __future__ import annotations

from sqlalchemy import create_engine, inspect

from tests.conftest import ROOT, alembic_config


def test_migrations_upgrade_and_downgrade(schema_url: str) -> None:
    from alembic import command

    cfg = alembic_config()
    command.upgrade(cfg, "head")
    tables = set(inspect(create_engine(schema_url)).get_table_names())
    assert {"platforms", "sources", "runs", "postings", "posting_changes"} <= tables
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


def test_seed_and_serve(db: str) -> None:
    from fastapi.testclient import TestClient

    from indexer.api.app import app
    from indexer.seeding import seed_database

    client = TestClient(app)
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/v1/stats").json() == {
        "platforms": 0,
        "sources": 0,
        "open_postings": 0,
        "runs_24h": 0,
    }
    assert client.get("/").status_code == 200

    seeds = [ROOT / "seeds" / "greenhouse.yaml", ROOT / "seeds" / "lever.yaml"]
    list(seed_database(seeds))
    list(seed_database(seeds))  # idempotent
    platforms = client.get("/v1/platforms").json()
    assert [(p["slug"], p["sources"]) for p in platforms] == [("greenhouse", 5), ("lever", 6)]
    assert len(client.get("/v1/sources").json()) == 11
