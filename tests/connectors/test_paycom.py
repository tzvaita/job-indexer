"""Paycom connector against responses recorded live on 2026-11-21 (Network Doctor: four
jobs and one job's details). The portal's session token is replaced by TEST-SESSION."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.paycom import PaycomConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "paycom"
TOKEN = "e8dcaf9ab362e130c697bfd5404d08f9"


def ctx_for(*, shifting: bool = False, missing: bool = False) -> FetchContext:
    listing = json.loads((FIXTURES / "networkdoctor_search.json").read_text())
    reads: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.paycomonline.net":
            if missing:
                return httpx.Response(200, text="<p>Job board does not exist</p>")
            return httpx.Response(200, text=(FIXTURES / "networkdoctor_portal.html").read_text())
        assert request.headers["authorization"] == "TEST-SESSION"
        if request.url.path.endswith("/search"):
            reads.append(1)
            body = json.loads(json.dumps(listing))
            if shifting:  # every read sees a different count
                body["jobPostingPreviewsCount"] = len(reads) * 10
            return httpx.Response(200, json=body)
        return httpx.Response(200, text=(FIXTURES / "networkdoctor_304811.json").read_text())

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.reads = reads  # type: ignore[attr-defined]
    return ctx


def test_detect() -> None:
    connector = PaycomConnector()
    ref = connector.detect(
        f"https://www.paycomonline.net/v4/ats/web.php/portal/{TOKEN}/career-page"
    )
    assert ref is not None and ref.identifier == TOKEN
    assert connector.detect("https://www.paycomonline.net/") is None


async def test_network_doctor() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(PaycomConnector(), SourceRef("paycom", TOKEN), ctx)
    assert result.status == "ok" and result.listed == 4 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "304811")
    assert r.title == "Client AI Solutions Architect"
    assert r.company.startswith("NETWORK DOCTOR")
    assert "Englewood Cliffs" in r.location
    assert r.salary is not None and (r.salary.min, r.salary.max) == (120000, 150000)
    assert r.employment_type is not None and r.employment_type.value == "full_time"
    assert "Qualifications" in r.description_html
    assert r.source_url.endswith(f"/portal/{TOKEN}/jobs/304811")


async def test_list_that_keeps_changing_fails() -> None:
    async with ctx_for(shifting=True) as ctx:
        result = await dry_run(PaycomConnector(), SourceRef("paycom", TOKEN), ctx)
    # Three reads, each stopping at its second page when the count has moved.
    assert result.status == "failed" and "kept changing" in (result.error or "")
    assert len(ctx.reads) == 6


async def test_retired_portal() -> None:
    async with ctx_for(missing=True) as ctx:
        result = await dry_run(PaycomConnector(), SourceRef("paycom", TOKEN), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
