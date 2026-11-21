"""Ashby connector against responses recorded live on 2026-11-21 (Linear, Ramp, Notion)."""

from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from indexer.connectors.ashby import AshbyConnector
from indexer.connectors.base import SourceRef
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "ashby"
ashby = AshbyConnector()


def load(name: str):
    return json.loads((FIXTURES / name).read_text())


def ctx_for(body: dict | None, *, status: int = 200) -> FetchContext:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if body is None:
            return httpx.Response(status, text="Not Found")
        return httpx.Response(status, json=body)

    ctx = FetchContext(
        user_agent="t",
        rate_per_host=0,
        backoff_base=0,
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    )
    ctx.seen = seen  # type: ignore[attr-defined]
    return ctx


def board(name: str, company: str | None = None) -> SourceRef:
    return SourceRef(platform="ashby", identifier=name, company_name=company)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [
        ("https://jobs.ashbyhq.com/linear", "linear"),
        ("https://jobs.ashbyhq.com/Linear/d3bc1ced-3ce4-4086-a050-555055dbb1ff", "linear"),
        ("jobs.ashbyhq.com/ramp/abc/application", "ramp"),
        ("https://api.ashbyhq.com/posting-api/job-board/notion?includeCompensation=true", "notion"),
        ("https://jobs.ashbyhq.com/marathon%20fusion", "marathon fusion"),
    ],
)
def test_detect(url: str, identifier: str) -> None:
    ref = ashby.detect(url)
    assert ref is not None and ref.identifier == identifier
    assert ref.url.startswith("https://jobs.ashbyhq.com/")


@pytest.mark.parametrize(
    "url",
    [
        "https://jobs.ashbyhq.com/",
        "https://api.ashbyhq.com/posting-api/job-board",
        "https://jobs.lever.co/linear",
    ],
)
def test_detect_rejects(url: str) -> None:
    assert ashby.detect(url) is None


async def test_linear_board_is_valid() -> None:
    body = load("linear_jobs.json")
    async with ctx_for(body) as ctx:
        result = await dry_run(ashby, board("linear", "Linear"), ctx)
    assert result.status == "ok" and result.complete
    assert len(result.records) == len(body["jobs"]) == 32 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert ctx.requests == 1
    request = ctx.seen[0]
    assert request.url.path == "/posting-api/job-board/linear"
    assert request.url.params["includeCompensation"] == "true"

    r = next(r for r in result.records if r.external_id.startswith("d3bc1ced"))
    assert r.title == "Senior / Staff Fullstack Engineer"
    assert r.company == "Linear"
    assert r.location == "Europe"
    assert r.remote == "remote"
    assert r.employment_type == "full_time"
    assert r.posted_at is not None and r.posted_at.year == 2021
    assert r.source_url == "https://jobs.ashbyhq.com/linear/d3bc1ced-3ce4-4086-a050-555055dbb1ff"
    assert r.apply_url.endswith("/application")
    assert r.description_text.startswith("At Linear, we're building")


async def test_ramp_salary_tiers_and_locations() -> None:
    async with ctx_for(load("ramp_sample.json")) as ctx:
        result = await dry_run(ashby, board("ramp", "Ramp"), ctx)
    by_id = {r.external_id[:8]: r for r in result.records}

    one_tier = by_id["34413f8d"]
    assert (one_tier.salary.min, one_tier.salary.max, one_tier.salary.currency) == (
        Decimal("211400"),
        Decimal("290600"),
        "USD",
    )
    assert one_tier.salary.period == "year"
    assert one_tier.salary.raw == "$211.4K - $290.6K"
    assert one_tier.location == "New York, NY (HQ)"
    assert one_tier.locations == [
        "New York, NY (HQ)",
        "Remote (Canada)",
        "Remote (US)",
        "Miami, FL",
    ]
    assert one_tier.remote == "hybrid"

    # Two tiers in one currency: lowest minimum, highest maximum.
    two_tiers = by_id["707d5f91"]
    assert (two_tiers.salary.min, two_tiers.salary.max) == (Decimal("383000"), Decimal("425000"))

    # USD and CAD tiers: only the summary text survives.
    mixed = by_id["ad8bb2ef"]
    assert (mixed.salary.min, mixed.salary.max, mixed.salary.currency) == (None, None, None)
    assert mixed.salary.raw == "$155K - $230K"

    intern = by_id["b39ceb08"]
    assert intern.employment_type == "internship"
    assert (intern.salary.min, intern.salary.period) == (Decimal("12500"), "month")

    assert by_id["e0b64893"].remote == "onsite"


async def test_notion_without_workplace_or_compensation() -> None:
    async with ctx_for(load("notion_sample.json")) as ctx:
        result = await dry_run(ashby, board("notion", "Notion"), ctx)
    by_id = {r.external_id[:8]: r for r in result.records}
    unknown = by_id["886bb3d2"]
    assert unknown.remote is None  # workplaceType null: not guessed
    assert unknown.salary is None  # compensation hidden by the employer
    assert by_id["f1f9e19d"].employment_type == "contract"
    assert by_id["1fc309c8"].locations == ["San Francisco, California", "New York, New York"]


async def test_unlisted_jobs_are_skipped() -> None:
    body = copy.deepcopy(load("notion_sample.json"))
    body["jobs"][0]["isListed"] = False
    async with ctx_for(body) as ctx:
        result = await dry_run(ashby, board("notion"), ctx)
    assert result.listed == 3


async def test_unknown_board_and_errors() -> None:
    async with ctx_for(None, status=404) as ctx:
        missing = await dry_run(ashby, board("no-such-board-xyz123"), ctx)
    assert missing.status == "failed" and missing.error_class == "SourceNotFound"

    async with ctx_for({"error": "boom"}, status=500) as ctx:
        broken = await dry_run(ashby, board("linear"), ctx)
    assert broken.status == "failed" and broken.error_class == "IncompleteRun"

    async with ctx_for({"unexpected": True}) as ctx:
        odd = await dry_run(ashby, board("linear"), ctx)
    assert odd.status == "failed" and odd.error_class == "IncompleteRun"

    async with ctx_for({"jobs": [], "apiVersion": "1"}) as ctx:
        empty = await dry_run(ashby, board("linear"), ctx)
    assert empty.status == "ok" and empty.listed == 0


async def test_board_names_with_spaces_are_encoded() -> None:
    async with ctx_for({"jobs": [], "apiVersion": "1"}) as ctx:
        await dry_run(ashby, board("marathon fusion"), ctx)
    assert ctx.seen[0].url.raw_path.startswith(b"/posting-api/job-board/marathon%20fusion")
