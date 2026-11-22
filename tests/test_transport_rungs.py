"""Rung 2 (curl_cffi) and how a source's transport is chosen: always from configuration,
never automatically (CLAUDE.md section 7)."""

from __future__ import annotations

from sqlalchemy import select
from typer.testing import CliRunner

from indexer.cli import app
from indexer.connectors.base import Transport
from indexer.connectors.greenhouse import GreenhouseConnector
from indexer.db import session_scope
from indexer.models import Platform, Run, Source
from indexer.scheduler import make_fetch_context, source_transport
from indexer.sources import upsert_platform
from indexer.transport import FetchContext
from indexer.transport.fingerprint import FingerprintTransport
from tests.test_pipeline import FakeGreenhouse, add_source, load


def test_overrides_apply_in_order() -> None:
    base = Transport(client="http", rate_per_host=2.0)
    t = base.with_overrides({"client": "fingerprint"}, {"rate_per_host": 0.5})
    assert (t.client, t.rate_per_host, t.rung) == ("fingerprint", 0.5, 2)
    assert base.with_overrides(None, {}).rung == 1


async def test_the_fingerprint_client_uses_curl_cffi() -> None:
    async with FetchContext(user_agent="t", client="fingerprint") as ctx:
        assert isinstance(ctx._client._transport, FingerprintTransport)  # noqa: SLF001
        assert ctx.transport_rung == 2
    async with FetchContext(user_agent="t") as ctx:
        assert not isinstance(ctx._client._transport, FingerprintTransport)  # noqa: SLF001


def test_source_and_platform_settings(db: str) -> None:
    source_id = add_source("greenhouse", "discord")
    gh = GreenhouseConnector()
    assert source_transport(gh, source_id).rung == 1
    runner = CliRunner()
    assert runner.invoke(app, ["transport", "set", "greenhouse", "fingerprint"]).exit_code == 0
    assert source_transport(gh, source_id).rung == 2
    # Re-seeding refreshes the connector's defaults but keeps a person's override.
    with session_scope() as session:
        upsert_platform(session, "greenhouse")
    assert source_transport(gh, source_id).rung == 2
    # A source's own setting wins over its platform's.
    assert runner.invoke(app, ["transport", "set", "greenhouse:discord", "http"]).exit_code == 0
    assert source_transport(gh, source_id).rung == 1
    assert runner.invoke(app, ["transport", "set", "greenhouse:discord", "default"]).exit_code == 0
    assert runner.invoke(app, ["transport", "set", "greenhouse", "default"]).exit_code == 0
    assert source_transport(gh, source_id).rung == 1
    with session_scope() as session:
        platform = session.scalars(select(Platform).where(Platform.slug == "greenhouse")).one()
        assert not (platform.transport or {}).get("override")
        assert session.get(Source, source_id).transport_override is None


async def test_runs_record_the_rung_they_used(db: str) -> None:
    board = FakeGreenhouse(load("greenhouse/discord_jobs.json")["jobs"][:2])
    source_id = add_source("greenhouse", "discord")
    ctx = board.ctx()
    ctx.transport_rung = 2  # as a fingerprint context would report
    from indexer.pipeline import run_source

    async with ctx:
        await run_source(source_id, ctx)
    with session_scope() as session:
        run = session.scalars(select(Run).order_by(Run.id.desc())).first()
        assert run.transport_rung == 2
    fetch = make_fetch_context(GreenhouseConnector(), source_id=source_id, shared_limits=False)
    assert fetch.client == "http" and fetch.transport_rung == 1


def test_a_client_can_be_tried_without_config(db: str) -> None:
    source_id = add_source("greenhouse", "discord")
    fetch = make_fetch_context(
        GreenhouseConnector(), source_id=source_id, shared_limits=False, client="fingerprint"
    )
    assert (fetch.client, fetch.transport_rung) == ("fingerprint", 2)
    assert source_transport(GreenhouseConnector(), source_id).rung == 1  # nothing stored
