"""Oracle Recruiting connector against responses recorded live on 2026-11-21: Swansea
Council (22 requisitions) and one St. Joseph's Health requisition's details."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from indexer.connectors import oracle as oracle_module
from indexer.connectors.base import SourceRef
from indexer.connectors.oracle import OracleConnector, _company, _pay
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "oracle"
oracle = OracleConnector()
SOURCE = SourceRef("oracle", "enyj.fa.em3.oraclecloud.com/CX_1001", company_name="Swansea Council")


def ctx_for(*, page_size: int = 200, short: int = 0) -> FetchContext:
    listing = json.loads((FIXTURES / "enyj_cx1001_offset0.json").read_text())
    reqs = listing["items"][0]["requisitionList"]

    def handler(request: httpx.Request) -> httpx.Response:
        finder = request.url.params["finder"]
        if request.url.path.endswith("/recruitingCEJobRequisitions"):
            offset = int(finder.split("offset=")[1].split(",")[0])
            body = json.loads(json.dumps(listing))
            page = reqs[offset : offset + page_size]
            last = offset + page_size >= len(reqs)
            body["items"][0]["requisitionList"] = page[:-short] if short and last else page
            return httpx.Response(200, json=body)
        return httpx.Response(200, text=(FIXTURES / "enyj_detail_639.json").read_text())

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_detect() -> None:
    ref = oracle.detect(
        "https://enyj.fa.em3.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001/jobs"
    )
    assert ref is not None and ref.identifier == "enyj.fa.em3.oraclecloud.com/CX_1001"
    ref = oracle.detect("https://fa-eyip-saasfaprod1.fa.ocs.oraclecloud.com/")
    assert ref is not None and ref.identifier.endswith("/CX_1")
    assert oracle.detect("https://www.oracle.com/careers/") is None


async def test_swansea() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(oracle, SOURCE, ctx)
    assert result.status == "ok" and result.listed == 22 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "639")
    assert r.title == "Passenger Assistant - Handyperson"
    assert r.company == "Swansea Council"
    assert r.location == "Swansea, United Kingdom"
    assert r.employment_type is not None and r.employment_type.value == "part_time"
    assert r.source_url.endswith("/sites/CX_1001/job/639")
    assert r.requisition_id == "639"


async def test_paging_and_a_short_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(oracle_module, "PAGE_LIMIT", 10)
    async with ctx_for(page_size=10) as ctx:
        result = await dry_run(oracle, SOURCE, ctx, limit=1)
    assert result.status == "ok" and result.listed == 22
    async with ctx_for(page_size=10, short=2) as ctx:  # 2 of 22 missing
        result = await dry_run(oracle, SOURCE, ctx, limit=1)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


async def test_one_counted_job_never_served_is_tolerated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(oracle_module, "PAGE_LIMIT", 10)
    async with ctx_for(page_size=10, short=1) as ctx:  # the last page one short
        result = await dry_run(oracle, SOURCE, ctx, limit=1)
    assert result.status == "ok"


def test_pay_field_and_generated_names() -> None:
    detail = json.loads((FIXTURES / "eyip_detail_20261840.json").read_text())["items"][0]
    assert _pay(detail["requisitionFlexFields"]) == "22.64 - 31.70 per hour"
    job = {"BusinessUnit": "St. Joseph's University Medical Center"}
    assert _company("Fa Eyip Saasfaprod1", job) == "St. Joseph's University Medical Center"
    assert _company("Swansea Council", job) == "Swansea Council"
