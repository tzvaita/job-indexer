"""Migrations, seeding and the empty API against a real Postgres."""

from __future__ import annotations

from sqlalchemy import create_engine, inspect

from tests.conftest import ROOT, alembic_config


def test_migrations_upgrade_and_downgrade(schema_url: str) -> None:
    from alembic import command

    cfg = alembic_config()
    command.upgrade(cfg, "heads")
    tables = set(inspect(create_engine(schema_url)).get_table_names())
    assert {
        "platforms",
        "sources",
        "runs",
        "postings",
        "posting_changes",
        "fetch_failures",
        "alerts",
        "host_rate_limits",
        "procrastinate_jobs",
    } <= tables
    # Procrastinate's migrations are irreversible; ours go down and up again.
    command.downgrade(cfg, "indexer@base")
    command.upgrade(cfg, "heads")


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
    assert len(platforms) == 78  # the whole catalogue, most still planned
    with_sources = [(p["slug"], p["sources"], p["build_status"]) for p in platforms if p["sources"]]
    assert with_sources == [("greenhouse", 5, "building"), ("lever", 6, "building")]
    assert len(client.get("/v1/sources").json()) == 11
