"""Lever connector against responses recorded live on 2026-11-13."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from indexer.connectors import lever as lever_module
from indexer.connectors.base import SourceRef
from indexer.connectors.lever import LeverConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "lever"
lever = LeverConnector()


def load(name: str):
    return json.loads((FIXTURES / name).read_text())


def paged_ctx(jobs: list[dict] | None, *, status: int = 200, fail_from_skip: int | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        skip = int(request.url.params.get("skip", 0))
        limit = int(request.url.params.get("limit", 10_000))
        if fail_from_skip is not None and skip >= fail_from_skip:
            return httpx.Response(500)
        if jobs is None:
            return httpx.Response(status, json=load("not_found.json"))
        return httpx.Response(200, json=jobs[skip : skip + limit])

    return FetchContext(
        user_agent="t",
        rate_per_host=0,
        backoff_base=0,
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    )


def site(slug: str, company: str | None = None) -> SourceRef:
    return SourceRef(platform="lever", identifier=slug, company_name=company)


@pytest.mark.parametrize(
    ("url", "slug"),
    [
        ("https://jobs.lever.co/spotify", "spotify"),
        ("https://jobs.lever.co/Spotify/2a55d6c9-c564-443a-be3e-a3851db5a93b", "spotify"),
        ("https://jobs.lever.co/zoox/abc/apply", "zoox"),
        ("https://api.lever.co/v0/postings/palantir?mode=json", "palantir"),
    ],
)
def test_detect(url: str, slug: str) -> None:
    ref = lever.detect(url)
    assert ref is not None and ref.identifier == slug


@pytest.mark.parametrize(
    "url", ["https://jobs.lever.co/", "https://boards.greenhouse.io/x", "https://api.lever.co/v0"]
)
def test_detect_rejects(url: str) -> None:
    assert lever.detect(url) is None


async def test_spotify_sample_normalises() -> None:
    jobs = load("spotify_postings_sample.json")
    async with paged_ctx(jobs) as ctx:
        result = await dry_run(lever, site("spotify", "Spotify"), ctx)
    assert result.status == "ok" and result.complete and len(result.records) == 5
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = result.records[0]
    assert r.external_id == "2a55d6c9-c564-443a-be3e-a3851db5a93b"
    assert r.title == "Account Executive - Commercial, Spotify Technology"
    assert r.company == "Spotify"
    assert r.location == "New York, NY"
    assert r.remote == "hybrid"
    assert r.employment_type == "full_time"  # "Permanent"
    assert r.source_url == "https://jobs.lever.co/spotify/2a55d6c9-c564-443a-be3e-a3851db5a93b"
    assert r.apply_url.endswith("/apply")
    assert r.posted_at is not None and r.posted_at.year == 2026
    # Description joins intro, titled lists and the closing section.
    assert "<h3>What You&#x27;ll Do</h3>" in r.description_html
    assert "What You'll Do" in r.description_text
    assert "base range for this position" in r.description_text
    assert r.salary is None  # Spotify puts pay in the closing text only


async def test_zoox_salary_employment_and_locations() -> None:
    jobs = load("zoox_postings_sample.json")
    async with paged_ctx(jobs) as ctx:
        result = await dry_run(lever, site("zoox", "Zoox"), ctx)
    by_id = {r.external_id[:8]: r for r in result.records}
    yearly = by_id["8befaec7"]
    assert (yearly.salary.min, yearly.salary.max, yearly.salary.currency) == (
        Decimal("123000"),
        Decimal("168000"),
        "USD",
    )
    assert yearly.salary.period == "year"
    hourly = by_id["1f58ca3f"]
    assert (hourly.salary.min, hourly.salary.max, hourly.salary.period) == (
        Decimal("43.25"),
        Decimal("52.5"),
        "hour",
    )
    assert by_id["0168ad29"].employment_type == "internship"  # "Internship/Co-op"
    contract = by_id["737259b5"]
    assert contract.employment_type == "contract"
    assert contract.locations == ["Foster City, CA", "San Diego, CA", "Seattle, WA"]
    assert contract.remote == "onsite"


async def test_paging_collects_every_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lever_module, "PAGE_SIZE", 2)
    jobs = load("spotify_postings_sample.json")  # 5 jobs -> pages of 2, 2, 1
    async with paged_ctx(jobs) as ctx:
        result = await dry_run(lever, site("spotify"), ctx)
    assert len(result.records) == 5 and ctx.requests == 3


async def test_failed_later_page_fails_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lever_module, "PAGE_SIZE", 2)
    async with paged_ctx(load("spotify_postings_sample.json"), fail_from_skip=2) as ctx:
        result = await dry_run(lever, site("spotify"), ctx)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


async def test_unknown_site_and_empty_site() -> None:
    async with paged_ctx(None, status=404) as ctx:
        missing = await dry_run(lever, site("no-such-lever-zz9"), ctx)
    assert missing.status == "failed" and missing.error_class == "SourceNotFound"

    async with paged_ctx(load("empty.json")) as ctx:
        empty = await dry_run(lever, site("wealthsimple"), ctx)
    # Zero jobs is a valid answer here; the step 3 safety check decides if it's suspect.
    assert empty.status == "ok" and empty.listed == 0
