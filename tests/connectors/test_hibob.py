"""HiBob connector against BIG's job-ad API recorded live on 2026-11-22 (25 ads)."""

from __future__ import annotations

from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.hibob import HiBobConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS, RemoteStatus
from indexer.transport import FetchContext

ADS = Path(__file__).parent.parent / "fixtures" / "hibob" / "big.json"
hibob = HiBobConnector()
SOURCE = SourceRef("hibob", "bjarkeingelsgroup", company_name="Bjarke Ingels Group")


def ctx_for() -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("companyidentifier") != "bjarkeingelsgroup":
            return httpx.Response(401)
        return httpx.Response(200, text=ADS.read_text())

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_detect() -> None:
    ref = hibob.detect("https://bjarkeingelsgroup.careers.hibob.com/jobs")
    assert ref is not None and ref.identifier == "bjarkeingelsgroup"
    assert hibob.detect("https://www.hibob.com/careers") is None


async def test_big() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(hibob, SOURCE, ctx)
    assert result.status == "ok" and result.listed == 25 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "04367db3-bf9b-4441-bf75-9fd8ad3d0e8d")
    assert r.title == "Design Assistant"
    assert r.location == "Barcelona, Spain"
    assert r.remote == RemoteStatus.ONSITE
    assert "Requirements" in r.description_html
    assert r.posted_at is not None and r.posted_at.year == 2025


async def test_unknown_company() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(hibob, SourceRef("hibob", "someoneelse"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
