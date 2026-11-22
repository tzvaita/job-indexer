"""Paycor connector against pages recorded live on 2026-11-22 (VISIT FLORIDA: two jobs)."""

from __future__ import annotations

from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.paycor import PaycorConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "paycor"
paycor = PaycorConnector()
CLIENT = "8a37b2194de6c673014df966a70801f5"


def ctx_for() -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        name = (
            "visitflorida_home.html"
            if "CareerHome" in request.url.path
            else "visitflorida_job.html"
        )
        return httpx.Response(200, text=(FIXTURES / name).read_text())

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_detect() -> None:
    ref = paycor.detect(f"http://recruitingbypaycor.com/career/CareerHome.action?clientId={CLIENT}")
    assert ref is not None and ref.identifier == CLIENT


async def test_visit_florida() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(
            paycor, SourceRef("paycor", CLIENT, company_name="VISIT FLORIDA"), ctx
        )
    assert result.status == "ok" and result.listed == 2 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = result.records[0]
    assert r.title == "Information Specialist"
    assert r.requisition_id == "776"
    assert "VISIT FLORIDA" in r.description_text
