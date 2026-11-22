"""Eightfold connector against responses recorded live on 2026-11-21 (AARP: 59 positions,
six search pages, and one position's details)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.eightfold import EightfoldConnector, _drop_partial
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS, RemoteStatus
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "eightfold"
eightfold = EightfoldConnector()
SOURCE = SourceRef("eightfold", "aarp.eightfold.ai/aarp.org", company_name="AARP")


def ctx_for(*, drop_page: int | None = None, careers: str | None = None) -> FetchContext:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/careers":
            calls.append("careers")
            return httpx.Response(200, text=careers or "")
        if path.endswith("/search"):
            start = int(request.url.params["start"])
            calls.append(f"search{start}")
            assert request.url.params["domain"] == "aarp.org"
            body = json.loads((FIXTURES / f"aarp_start{start}.json").read_text())
            if start == drop_page:
                body["data"]["positions"] = body["data"]["positions"][:5]
            return httpx.Response(200, json=body)
        calls.append("detail")
        return httpx.Response(200, text=(FIXTURES / "aarp_1443154584242.json").read_text())

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.calls = calls  # type: ignore[attr-defined]
    return ctx


@pytest.mark.parametrize(
    ("url", "identifier"),
    [("https://aarp.eightfold.ai/careers", "aarp.eightfold.ai"),
     ("https://aarp.eightfold.ai/careers?domain=aarp.org", "aarp.eightfold.ai/aarp.org")],
)  # fmt: skip
def test_detect(url: str, identifier: str) -> None:
    ref = eightfold.detect(url)
    assert ref is not None and ref.identifier == identifier


def test_drop_partial() -> None:
    assert _drop_partial(["San Jose, CA, US", "CA,US"]) == ["San Jose, CA, US"]


async def test_aarp_every_page() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(eightfold, SOURCE, ctx)
    assert result.status == "ok" and result.listed == 59 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert [c for c in ctx.calls if c.startswith("search")] == [
        f"search{n}" for n in range(0, 60, 10)
    ]
    r = next(r for r in result.records if r.external_id == "1443154584242")
    assert r.title == "Program Manager"
    assert r.company == "AARP"
    assert r.location == "New York, NY, US"
    assert r.remote == RemoteStatus.ONSITE
    assert r.requisition_id == "2026-8031"
    assert r.posted_at is not None
    assert r.source_url == "https://apply.aarp.org/careers/job/1443154584242"


async def test_short_page_fails_the_run() -> None:
    async with ctx_for(drop_page=20) as ctx:
        result = await dry_run(eightfold, SOURCE, ctx)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


async def test_domain_from_careers_page() -> None:
    page = '<a href="/careers?domain=aarp.org&query=x">jobs</a>'
    async with ctx_for(careers=page) as ctx:
        result = await dry_run(eightfold, SourceRef("eightfold", "aarp.eightfold.ai"), ctx, limit=1)
    assert result.status == "ok" and ctx.calls[0] == "careers"


async def test_domain_from_page_config() -> None:
    page = "<script>var c = {&#34;domain&#34;: &#34;aarp.org&#34;, &#34;x&#34;: 1}</script>"
    async with ctx_for(careers=page) as ctx:
        result = await dry_run(eightfold, SourceRef("eightfold", "aarp.eightfold.ai"), ctx, limit=1)
    assert result.status == "ok"


async def test_repeated_rows_count_towards_the_total() -> None:
    """A page that repeats a job already served still fills its rows."""
    page0 = json.loads((FIXTURES / "aarp_start0.json").read_text())
    page0["data"]["positions"][9] = page0["data"]["positions"][0]  # one job twice

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search"):
            start = int(request.url.params["start"])
            body = (
                page0
                if start == 0
                else json.loads((FIXTURES / f"aarp_start{start}.json").read_text())
            )
            return httpx.Response(200, json=body)
        return httpx.Response(200, text=(FIXTURES / "aarp_1443154584242.json").read_text())

    async with FetchContext(user_agent="t", rate_per_host=0, max_attempts=1,
                            transport=httpx.MockTransport(handler)) as ctx:  # fmt: skip
        result = await dry_run(eightfold, SOURCE, ctx, limit=1)
    assert result.status == "ok" and result.listed == 58


# --- tenants without the newer search (403 "PCSX is not enabled"): the older jobs API.
# Albemarle, recorded live on 2026-11-22: 60 jobs in six pages, and one job's details.
import gzip  # noqa: E402

ALBEMARLE = SourceRef("eightfold", "albemarle.eightfold.ai/albemarle.com", company_name="Albemarle")


def v2_ctx(*, short_page: int | None = None) -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/pcsx/search"):
            return httpx.Response(403, json={"message": "PCSX is not enabled for this user."})
        if path == "/api/apply/v2/jobs":
            start = int(request.url.params["start"])
            body = json.loads(
                gzip.decompress((FIXTURES / f"albemarle_v2_start{start}.json.gz").read_bytes())
            )
            if start == short_page:
                body["positions"] = body["positions"][:3]
            return httpx.Response(200, json=body)
        assert path == "/api/apply/v2/jobs/1099557229300"
        return httpx.Response(200, text=(FIXTURES / "albemarle_v2_1099557229300.json").read_text())

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


async def test_older_api_lists_every_job() -> None:
    async with v2_ctx() as ctx:
        jobs = [raw async for raw in eightfold.list_jobs(ALBEMARLE, ctx)]
    assert len(jobs) == 60 and len({j.external_id for j in jobs}) == 60


async def test_older_api_short_list_is_incomplete() -> None:
    async with v2_ctx(short_page=20) as ctx:
        result = await dry_run(eightfold, ALBEMARLE, ctx, details=False)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


async def test_older_api_job_normalises() -> None:
    async with v2_ctx() as ctx:
        jobs = [j async for j in eightfold.list_jobs(ALBEMARLE, ctx)]
        raw = next(j for j in jobs if j.external_id == "1099557229300")
        raw = await eightfold.fetch_detail(raw, ctx)
    record = eightfold.normalise(raw)
    assert record.title == "Global Ocean Logistics Procurement Manager"
    assert "Charlotte" in str(record.location)
    assert len(record.description_text) > 1000
    assert record.source_url.startswith("https://albemarle.eightfold.ai/careers/job/1099557229300")
    assert record.requisition_id == "REQ-31900"
    for name in REQUIRED_FIELDS:
        assert getattr(record, name), name
