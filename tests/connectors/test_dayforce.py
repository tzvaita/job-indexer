"""Dayforce connector against feeds recorded live on 2026-11-21 (Harrington Industrial
Plastics, RainCity Housing)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.dayforce import DayforceConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "dayforce"
dayforce = DayforceConnector()


def ctx_for(tenant: str | None, *, status: int = 200) -> FetchContext:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "www.dayforcehcm.com":  # the real API redirects regionally
            return httpx.Response(
                302, headers={"location": str(request.url).replace("www.", "us262-services.")}
            )
        if status != 200:
            return httpx.Response(status)
        body = (FIXTURES / f"{tenant}.json").read_text() if tenant else "[]"
        return httpx.Response(200, text=body)

    ctx = FetchContext(
        user_agent="t",
        rate_per_host=0,
        backoff_base=0,
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    )
    ctx.seen = seen  # type: ignore[attr-defined]
    return ctx


def site(identifier: str) -> SourceRef:
    return SourceRef(platform="dayforce", identifier=identifier)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [
        ("https://jobs.dayforcehcm.com/harrington/CANDIDATEPORTAL", "harrington/candidateportal"),
        ("https://jobs.dayforcehcm.com/en-US/kss/CANDIDATEPORTAL/jobs/12", "kss/candidateportal"),
    ],
)
def test_detect(url: str, identifier: str) -> None:
    ref = dayforce.detect(url)
    assert ref is not None and ref.identifier == identifier


@pytest.mark.parametrize(
    "url", ["https://jobs.dayforcehcm.com/harrington", "https://www.dayforcehcm.com/x/y"]
)
def test_detect_rejects(url: str) -> None:
    assert dayforce.detect(url) is None


async def test_rows_per_location_merge_and_hiring_rates() -> None:
    async with ctx_for("harrington") as ctx:
        result = await dry_run(dayforce, site("harrington/candidateportal"), ctx)
    assert result.status == "ok" and not result.invalid
    assert result.listed == 4  # 8 rows, 4 jobs
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    first = ctx.seen[0].url
    assert first.path == "/api/harrington/V1/JobFeeds"
    assert first.params["internalJobBoardCode"] == "candidateportal"
    by_id = {r.external_id: r for r in result.records}
    sales = by_id["1946"]
    assert sales.title == "Outside Sales"
    assert sales.company == "Harrington Industrial Plastics"
    assert [loc.split(",")[0] for loc in sales.locations] == [
        "Albany",
        "Rochester",
        "Buffalo",
        "Jamestown",
    ]
    assert (sales.salary.min, sales.salary.max, sales.salary.currency, sales.salary.period) == (
        Decimal("70000.0"),
        Decimal("80000.0"),
        "USD",
        None,
    )
    assert sales.requisition_id == "294"
    assert sales.posted_at is not None and sales.posted_at.year == 2025
    assert sales.description_html.startswith("<p>Founded in 1959")
    assert sales.apply_url.endswith("/jobs/1946/apply")
    assert by_id["2759"].locations == ["Fort Wayne, IN, US"]  # "US" and "USA" rows
    assert by_id["4369"].remote == "remote"


async def test_canadian_tenant_and_empty_feed() -> None:
    async with ctx_for("raincity") as ctx:
        result = await dry_run(dayforce, site("raincity/candidateportal"), ctx)
    assert len(result.records) == 3 and result.records[0].location.endswith(", CA")

    async with ctx_for(None) as ctx:
        empty = await dry_run(dayforce, site("nosuchtenantxyz/candidateportal"), ctx)
    assert empty.status == "ok" and empty.listed == 0  # unknown tenants answer []

    async with ctx_for("raincity", status=503) as ctx:
        down = await dry_run(dayforce, site("raincity/candidateportal"), ctx)
    assert down.status == "failed" and down.error_class == "IncompleteRun"
