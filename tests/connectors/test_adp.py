"""ADP Workforce Now connector against responses recorded live on 2026-11-22 (First
Financial: three requisitions and one requisition's details)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from indexer.connectors import adp as adp_module
from indexer.connectors.adp import AdpConnector, _salary
from indexer.connectors.base import SourceRef
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS, SalaryPeriod
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "adp"
adp = AdpConnector()
ID = "17283487-3309-4218-8bce-ba5c86839bb6/19000101_000001"
SOURCE = SourceRef("adp", ID, company_name="First Financial")


def ctx_for(*, unknown: bool = False, short: bool = False, cap: int = 0) -> FetchContext:
    listing = json.loads((FIXTURES / "firstfinancial_list.json").read_text())
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if unknown:
            return httpx.Response(404)
        if request.url.path.endswith("/job-requisitions"):
            skip, top = int(request.url.params["$skip"]), int(request.url.params["$top"])
            top = min(top, cap) if cap else top
            calls.append(f"skip{skip}")
            page = listing["jobRequisitions"][skip : skip + top]
            if short and skip:
                page = []
            return httpx.Response(200, json={**listing, "jobRequisitions": page})
        calls.append("detail")
        return httpx.Response(200, text=(FIXTURES / "firstfinancial_detail.json").read_text())

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.calls = calls  # type: ignore[attr-defined]
    return ctx


def test_detect() -> None:
    ref = adp.detect(
        "https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html"
        "?cid=17283487-3309-4218-8bce-ba5c86839bb6&ccId=19000101_000001&lang=en_US"
    )
    assert ref is not None and ref.identifier == ID
    assert adp.detect("https://workforcenow.adp.com/") is None


async def test_first_financial() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(adp, SOURCE, ctx)
    assert result.status == "ok" and result.listed == 3 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "9200693251666_4")
    assert r.title == "Financial Services Representative I"
    assert r.location == "Towson, MD, US"
    assert r.requisition_id == "1418"
    assert r.salary is not None and (r.salary.min, r.salary.max) == (20, 26)
    assert r.salary.period == SalaryPeriod.HOUR and r.salary.currency == "USD"
    assert r.employment_type is not None and r.employment_type.value == "full_time"
    assert "jobId=9200693251666_4" in r.source_url


async def test_paging_and_a_short_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(adp_module, "PAGE_SIZE", 2)
    async with ctx_for() as ctx:
        result = await dry_run(adp, SOURCE, ctx, limit=1)
    assert result.status == "ok" and result.listed == 3
    assert [c for c in ctx.calls if c.startswith("skip")] == ["skip0", "skip2"]
    async with ctx_for(short=True) as ctx:
        result = await dry_run(adp, SOURCE, ctx, limit=1)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


async def test_unknown_career_centre() -> None:
    async with ctx_for(unknown=True) as ctx:
        result = await dry_run(adp, SOURCE, ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"


def test_backwards_ranges() -> None:
    def job(low: float, high: float) -> dict:
        rate = {"currencyCode": "USD"}
        return {"payGradeRange": {"minimumRate": {**rate, "amountValue": low},
                                  "maximumRate": {**rate, "amountValue": high}}}  # fmt: skip

    swapped = _salary(job(68000, 65000))
    assert swapped is not None and (swapped.min, swapped.max) == (65000, 68000)
    mixed = _salary(job(60000, 28.85))  # two periods mixed: left as given
    assert mixed is not None and mixed.min == 60000


async def test_a_centre_that_serves_fewer_than_asked() -> None:
    async with ctx_for(cap=2) as ctx:  # asked for 100, served 2 a page
        result = await dry_run(adp, SOURCE, ctx, limit=1)
    assert result.status == "ok" and result.listed == 3
    assert [c for c in ctx.calls if c.startswith("skip")] == ["skip0", "skip2"]
