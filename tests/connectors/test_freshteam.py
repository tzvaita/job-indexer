"""Freshteam connector against pages recorded live on 2026-11-22 (Maxen Technologies:
two jobs; Freshteam's page for an unknown company)."""

from __future__ import annotations

from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.freshteam import FreshteamConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS, RemoteStatus
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "freshteam"
freshteam = FreshteamConnector()


def ctx_for(*, unknown: bool = False) -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/jobs":
            name = "unknown.html" if unknown else "maxen_jobs.html"
            return httpx.Response(200, text=(FIXTURES / name).read_text())
        return httpx.Response(200, text=(FIXTURES / "maxen_2y_zGAUpRe_m.html").read_text())

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_detect() -> None:
    ref = freshteam.detect("https://maxen.freshteam.com/jobs/2y_zGAUpRe_m/developer")
    assert ref is not None and ref.identifier == "maxen"


async def test_maxen() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(freshteam, SourceRef("freshteam", "maxen"), ctx)
    assert result.status == "ok" and result.listed == 2 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "2y_zGAUpRe_m")
    assert r.title.startswith("Développeur Full-Stack")
    assert r.company.startswith("Maxen")
    assert r.remote == RemoteStatus.REMOTE


async def test_unknown_company_page_served_as_200() -> None:
    async with ctx_for(unknown=True) as ctx:
        result = await dry_run(freshteam, SourceRef("freshteam", "sunsetindustries"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
