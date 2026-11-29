"""The new-machine smoke test: target export, dry runs and the report."""

from __future__ import annotations

import httpx
import pytest

from indexer import smoke
from indexer.db import session_scope
from indexer.transport import FetchContext
from tests.test_pipeline import FakeGreenhouse, add_source, load


async def test_export_picks_sources_whose_latest_run_was_ok(db: str) -> None:
    board = FakeGreenhouse(load("greenhouse/discord_jobs.json")["jobs"][:2])
    await board.run(add_source("greenhouse", "discord", "Discord"))
    with session_scope() as session:
        targets = smoke.export_targets(session)
    assert [(t.platform, t.identifier, t.client) for t in targets] == [
        ("greenhouse", "discord", "http")
    ]
    assert smoke.load(smoke.dump(targets)) == targets


async def test_smoke_reports_pass_and_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    jobs = load("greenhouse/discord_jobs.json")

    def handler(request: httpx.Request) -> httpx.Response:
        if "/boards/discord/" in request.url.path:
            return httpx.Response(200, json=jobs)
        return httpx.Response(404)

    real = FetchContext.__init__

    def init(self: FetchContext, **kwargs: object) -> None:
        real(self, **{**kwargs, "transport": httpx.MockTransport(handler), "max_attempts": 1})

    monkeypatch.setattr(FetchContext, "__init__", init)
    targets = [
        smoke.Target("greenhouse", "discord", None, "http", 0),
        smoke.Target("greenhouse", "gone-co", None, "http", 0),
    ]
    outcomes = await smoke.smoke(targets, limit=2)
    by_id = {o.target.identifier: o for o in outcomes}
    assert by_id["discord"].passed and by_id["discord"].valid == 2
    assert not by_id["gone-co"].passed and by_id["gone-co"].status == "failed"
    text = smoke.report(outcomes)
    assert "1 of 1 platforms passed" in text
    assert "no source passed" not in text
