"""Phenom connector against responses recorded live on 2026-11-21 (King: 12 jobs, one
job page). The search page's CSRF token is replaced by TEST-CSRF."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from indexer.connectors import phenom as phenom_module
from indexer.connectors.base import SourceRef
from indexer.connectors.phenom import PhenomConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "phenom"
phenom = PhenomConnector()
SOURCE = SourceRef("phenom", "careers.king.com/us/en", company_name="King")


def ctx_for(*, search_page: str = "king_search.html", drop_last: bool = False) -> FetchContext:
    listing = json.loads((FIXTURES / "king_widgets.json").read_text())
    jobs = listing["refineSearch"]["data"]["jobs"]
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search-results"):
            return httpx.Response(200, text=(FIXTURES / search_page).read_text())
        if request.url.path == "/widgets":
            assert request.headers["x-csrf-token"] == "TEST-CSRF"
            body = json.loads(request.content)
            calls.append(body["from"])
            page = jobs[body["from"] : body["from"] + body["size"]]
            if drop_last and body["from"] + body["size"] >= len(jobs):
                page = page[:-1]
            out = json.loads(json.dumps(listing))
            out["refineSearch"]["data"]["jobs"] = page
            return httpx.Response(200, json=out)
        return httpx.Response(200, text=(FIXTURES / "king_job_R028174.html").read_text())

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.calls = calls  # type: ignore[attr-defined]
    return ctx


async def test_king() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(phenom, SOURCE, ctx)
    assert result.status == "ok" and result.listed == 12 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "R028174")
    assert r.title == "Art Director | New Games"
    assert r.company == "King"
    assert r.location == "Stockholm, Stockholm County, Sweden"
    assert r.requisition_id == "R028174"
    assert "myworkdayjobs.com" in r.apply_url  # King applies through Workday
    assert r.source_url == "https://careers.king.com/us/en/job/R028174"


async def test_paging(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(phenom_module, "PAGE_SIZE", 5)
    async with ctx_for() as ctx:
        result = await dry_run(phenom, SOURCE, ctx, limit=1)
    assert result.status == "ok" and result.listed == 12 and ctx.calls == [0, 5, 10]
    async with ctx_for(drop_last=True) as ctx:
        result = await dry_run(phenom, SOURCE, ctx, limit=1)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


async def test_not_a_phenom_site() -> None:
    async with ctx_for(search_page="../phenom/king_widgets.json") as ctx:
        result = await dry_run(phenom, SourceRef("phenom", "jobs.example.com/us/en"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"


async def test_job_page_without_jsonld_uses_its_data_block() -> None:
    listing = json.loads((FIXTURES / "king_widgets.json").read_text())
    job = {"jobId": "26152", "title": "Field Officer", "location": "Ahmedabad, Gujarat, India"}
    listing["refineSearch"]["data"]["jobs"] = [job]
    listing["refineSearch"]["totalHits"] = 1

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search-results"):
            return httpx.Response(200, text=(FIXTURES / "king_search.html").read_text())
        if request.url.path == "/widgets":
            return httpx.Response(200, json=listing)
        return httpx.Response(200, text=(FIXTURES / "cadila_job_26152.html").read_text())

    async with FetchContext(user_agent="t", rate_per_host=0, max_attempts=1,
                            transport=httpx.MockTransport(handler)) as ctx:  # fmt: skip
        result = await dry_run(phenom, SourceRef("phenom", "careers.cadilapharma.com/in/en"), ctx)
    [r] = result.records
    assert "drive prescription generation" in r.description_text
