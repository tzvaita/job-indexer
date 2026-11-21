"""Breezy HR connector against responses recorded live on 2026-11-21 (3 Forks Services,
Bederr)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.breezy import BreezyConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "breezy"
breezy = BreezyConnector()


def ctx_for(company: str, *, list_status: int = 200, page_status: int = 200) -> FetchContext:
    paths: list[str] = []
    pages = {p.stem.split("_", 1)[1]: p.read_text() for p in FIXTURES.glob(f"{company}_*.html")}
    any_page = next(iter(pages.values()), "")

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/json":
            if list_status != 200:
                return httpx.Response(list_status, text="Not Found")
            return httpx.Response(200, text=(FIXTURES / f"{company}.json").read_text())
        if page_status != 200:
            return httpx.Response(page_status)
        position_id = request.url.path.split("/")[2].split("-")[0]
        return httpx.Response(200, text=pages.get(position_id, any_page))

    ctx = FetchContext(
        user_agent="t",
        rate_per_host=0,
        backoff_base=0,
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    )
    ctx.paths = paths  # type: ignore[attr-defined]
    return ctx


def site(name: str) -> SourceRef:
    return SourceRef(platform="breezy", identifier=name)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [
        ("https://3-forks-services.breezy.hr/", "3-forks-services"),
        ("https://bederr.breezy.hr/p/abc-some-role", "bederr"),
    ],
)
def test_detect(url: str, identifier: str) -> None:
    ref = breezy.detect(url)
    assert ref is not None and ref.identifier == identifier


@pytest.mark.parametrize("url", ["https://app.breezy.hr/signin", "https://breezy.hr/"])
def test_detect_rejects(url: str) -> None:
    assert breezy.detect(url) is None


async def test_positions_with_descriptions_and_salary_text() -> None:
    async with ctx_for("3-forks-services") as ctx:
        result = await dry_run(breezy, site("3-forks-services"), ctx)
    assert result.status == "ok" and len(result.records) == 12 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert ctx.paths.count("/json") == 1 and len(ctx.paths) == 13  # list + one page each
    by_id = {r.external_id: r for r in result.records}
    r = by_id["a71ca80ed7a4"]
    assert r.title == "Accounts Receivable Specialist"
    assert r.company == "3 Forks Services"
    assert r.location == "Williston, North Dakota, United States"
    assert r.employment_type == "full_time"
    assert r.remote is None  # is_remote false: not stated as on site
    assert r.posted_at is not None and r.posted_at.date().isoformat() == "2026-11-06"
    assert r.apply_url.endswith("/p/a71ca80ed7a4-accounts-receivable-specialist/apply")
    assert "Accounts Receivable Specialist" in r.description_text
    assert r.salary is None
    hourly = by_id["2e2ed9b7ae57"].salary
    assert (hourly.min, hourly.max, hourly.currency, hourly.period) == (
        Decimal("25"),
        Decimal("35"),
        "USD",
        "hour",
    )
    yearly = by_id["befa8be0409b"].salary
    assert (yearly.min, yearly.max, yearly.period) == (Decimal("110000"), Decimal("170000"), "year")


async def test_remote_position_abroad() -> None:
    async with ctx_for("bederr") as ctx:
        result = await dry_run(breezy, site("bederr"), ctx)
    [r] = result.records
    assert r.remote == "remote"
    assert r.location == "Lima, Peru"
    assert r.employment_type == "contract"


async def test_page_failure_is_partial_and_unknown_site_fails() -> None:
    async with ctx_for("bederr", page_status=500) as ctx:
        broken = await dry_run(breezy, site("bederr"), ctx)
    assert broken.status == "partial" and len(broken.invalid) == 1  # no description

    async with ctx_for("bederr", list_status=404) as ctx:
        missing = await dry_run(breezy, site("no-such-company-xyz123"), ctx)
    assert missing.status == "failed" and missing.error_class == "SourceNotFound"
