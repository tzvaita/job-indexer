"""Pinpoint connector against responses recorded live on 2026-11-21 (NCC Group,
Leading Edge Aviation)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.pinpoint import PinpointConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "pinpoint"
pinpoint = PinpointConnector()
PAGE = (FIXTURES / "leadingedgeaviation_job.html").read_text()  # posting 377455


def ctx_for(listing: str | None, *, status: int = 200, pages: bool = True) -> FetchContext:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/postings.json":
            if listing is None:
                return httpx.Response(status, text="Not Found")
            return httpx.Response(status, text=(FIXTURES / listing).read_text())
        if not pages:
            return httpx.Response(500)
        if request.url.path.endswith("d05f69c9-4070-43b0-88e0-53310f2b872c"):
            return httpx.Response(200, text=PAGE)
        return httpx.Response(200, text="<html><body>no JSON-LD here</body></html>")

    ctx = FetchContext(
        user_agent="t",
        rate_per_host=0,
        backoff_base=0,
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    )
    ctx.paths = paths  # type: ignore[attr-defined]
    return ctx


def site(name: str, company: str | None = None) -> SourceRef:
    return SourceRef(platform="pinpoint", identifier=name, company_name=company)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [
        ("https://nccgroup.pinpointhq.com/", "nccgroup"),
        ("https://nccgroup.pinpointhq.com/en/postings/77528efa-3a85", "nccgroup"),
    ],
)
def test_detect(url: str, identifier: str) -> None:
    ref = pinpoint.detect(url)
    assert ref is not None and ref.identifier == identifier


@pytest.mark.parametrize("url", ["https://www.pinpointhq.com/", "https://pinpointhq.com/x"])
def test_detect_rejects(url: str) -> None:
    assert pinpoint.detect(url) is None


async def test_ncc_group_sections_workplace_and_types() -> None:
    async with ctx_for("nccgroup_sample.json") as ctx:
        result = await dry_run(pinpoint, site("nccgroup", "NCC Group"), ctx)
    assert result.status == "ok" and len(result.records) == 4 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    by_id = {r.external_id: r for r in result.records}
    r = by_id["518021"]
    assert r.title == "Lead IT Infrastructure Engineer"
    assert r.company == "NCC Group"
    assert r.location == "Rijswijk, South Holland"
    assert r.remote == "hybrid"
    assert r.employment_type == "full_time"
    assert r.requisition_id == "R10215"
    assert r.salary is None  # compensation not visible
    assert "<h3>Key Responsibilities</h3>" in r.description_html
    assert "Job Benefits" in r.description_text
    assert r.apply_url.endswith("/applications/new")
    assert r.posted_at is None  # this page has no JSON-LD
    assert by_id["550508"].remote == "remote"
    assert by_id["550508"].employment_type == "temporary"  # fixed_term_contract
    assert by_id["599894"].remote == "onsite"


async def test_salary_and_posted_date_from_the_page() -> None:
    async with ctx_for("leadingedgeaviation.json") as ctx:
        result = await dry_run(pinpoint, site("leadingedgeaviation"), ctx)
    by_id = {r.external_id: r for r in result.records}
    r = by_id["377455"]
    assert (r.salary.min, r.salary.max, r.salary.currency, r.salary.period) == (
        Decimal("38000.0"),
        Decimal("55000.0"),
        "EUR",
        "year",
    )
    assert r.salary.raw == "€38,000 - €55,000 / year"
    assert r.posted_at is not None and r.posted_at.isoformat() == "2025-08-22T12:41:09+01:00"
    assert r.location == "Murcia, Alhama de Murcia"
    assert by_id["377457"].salary.currency == "GBP"


async def test_job_page_failure_is_partial() -> None:
    async with ctx_for("leadingedgeaviation.json", pages=False) as ctx:
        result = await dry_run(pinpoint, site("leadingedgeaviation"), ctx)
    # The record is complete without the page; only the date is missing.
    assert result.status == "partial" and not result.invalid
    assert all(r.posted_at is None for r in result.records)


async def test_unknown_site_and_errors() -> None:
    async with ctx_for(None, status=404) as ctx:
        missing = await dry_run(pinpoint, site("no-such-company-xyz123"), ctx)
    assert missing.status == "failed" and missing.error_class == "SourceNotFound"

    async with ctx_for(None, status=503) as ctx:
        down = await dry_run(pinpoint, site("nccgroup"), ctx)
    assert down.status == "failed" and down.error_class == "IncompleteRun"


async def test_board_of_placeholder_sample_jobs_is_not_a_real_board() -> None:
    # Recorded live: an unused Pinpoint account showing Pinpoint's sample jobs in
    # hipster ipsum ("Head of DEI - UK", "Customer Service Rep").
    async with ctx_for("ringier_demo_board.json") as ctx:
        result = await dry_run(pinpoint, site("ringier"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
    assert "placeholder" in result.error
