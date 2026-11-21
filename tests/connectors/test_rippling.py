"""Rippling connector against responses recorded live on 2026-11-21 (FlexAI, Mitchell
Wine Group)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.rippling import RipplingConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "rippling"
rippling = RipplingConnector()


def ctx_for(board: str, *, status: int = 200) -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        parts = request.url.path.strip("/").split("/")  # platform api ats v1 board X jobs [id]
        if status != 200:
            return httpx.Response(status, json={"error_code": "RESOURCE_NOT_FOUND"})
        if len(parts) == 7:
            return httpx.Response(200, text=(FIXTURES / f"{board}_jobs.json").read_text())
        return httpx.Response(200, text=(FIXTURES / f"{board}_{parts[7]}.json").read_text())

    return FetchContext(
        user_agent="t",
        rate_per_host=0,
        backoff_base=0,
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    )


def board(name: str) -> SourceRef:
    return SourceRef(platform="rippling", identifier=name)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [
        ("https://ats.rippling.com/flexai/jobs", "flexai"),
        ("https://ats.rippling.com/en-GB/11fs-group-ltd/jobs/abc", "11fs-group-ltd"),
        ("https://api.rippling.com/platform/api/ats/v1/board/mwg/jobs", "mwg"),
    ],
)
def test_detect(url: str, identifier: str) -> None:
    ref = rippling.detect(url)
    assert ref is not None and ref.identifier == identifier


@pytest.mark.parametrize("url", ["https://ats.rippling.com/", "https://www.rippling.com/careers"])
def test_detect_rejects(url: str) -> None:
    assert rippling.detect(url) is None


async def test_flexai_board() -> None:
    async with ctx_for("flexai") as ctx:
        result = await dry_run(rippling, board("flexai"), ctx)
    assert result.status == "ok" and len(result.records) == 5 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert ctx.requests == 6  # list + one detail each
    by_id = {r.external_id[:8]: r for r in result.records}
    r = by_id["280484ed"]
    assert r.title == "Director, Sales"
    assert r.company == "FlexAI"
    assert r.location == "San Jose, CA"
    assert r.employment_type == "full_time"
    assert r.posted_at is not None and r.posted_at.year == 2026
    assert (r.salary.min, r.salary.max, r.salary.currency, r.salary.period) == (
        Decimal("150000.0"),
        Decimal("250000.0"),
        "USD",
        "year",
    )
    assert "<h3>About FlexAI</h3>" in r.description_html
    assert r.apply_url == r.source_url + "/apply"
    assert by_id["d2b49eda"].salary is None  # no pay range for the Bangalore role


async def test_mitchell_wine_types_and_hourly_pay() -> None:
    async with ctx_for("mwg") as ctx:
        result = await dry_run(rippling, board("mwg"), ctx)
    by_id = {r.external_id[:8]: r for r in result.records}
    seasonal = by_id["3dbe39d9"]
    assert seasonal.employment_type == "temporary"  # TEMP, labelled "Temporary / Intern"
    assert (seasonal.salary.min, seasonal.salary.period) == (Decimal("18.0"), "hour")
    assert by_id["cfd12377"].employment_type == "contract"
    assert seasonal.company == "Mitchell Wine Group LLC"


async def test_unknown_board() -> None:
    async with ctx_for("flexai", status=404) as ctx:
        result = await dry_run(rippling, board("no-such-board-xyz123"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
