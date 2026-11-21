"""Gem connector against GraphQL responses recorded live on 2026-11-21 (43North,
Inspire Semiconductor)."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.gem import GemConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "gem"
gem = GemConnector()


def ctx_for(
    board: str, *, empty: bool = False, errors: bool = False, detail_errors: bool = False
) -> FetchContext:
    ops: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        [op] = json.loads(request.content)
        ops.append(op["operationName"])
        if errors:
            return httpx.Response(200, json=[{"errors": [{"message": "boom"}]}])
        if op["operationName"] == "JobBoardList":
            if empty:
                return httpx.Response(
                    200, json=[{"data": {"oatsExternalJobPostings": {"jobPostings": []}}}]
                )
            return httpx.Response(200, text=(FIXTURES / f"{board}_list.json").read_text())
        if detail_errors:
            return httpx.Response(200, json=[{"errors": [{"message": "not found"}]}])
        ext_id = op["variables"]["extId"]
        return httpx.Response(200, text=(FIXTURES / f"{board}_{ext_id}.json").read_text())

    ctx = FetchContext(
        user_agent="t",
        rate_per_host=0,
        backoff_base=0,
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    )
    ctx.ops = ops  # type: ignore[attr-defined]
    return ctx


def board(name: str, company: str | None = None) -> SourceRef:
    return SourceRef(platform="gem", identifier=name, company_name=company)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [("https://jobs.gem.com/43north", "43north"), ("jobs.gem.com/11x-ai/am9icG9zdDpS", "11x-ai")],
)
def test_detect(url: str, identifier: str) -> None:
    ref = gem.detect(url)
    assert ref is not None and ref.identifier == identifier


@pytest.mark.parametrize("url", ["https://jobs.gem.com/", "https://www.gem.com/43north"])
def test_detect_rejects(url: str) -> None:
    assert gem.detect(url) is None


async def test_board_with_compensation() -> None:
    async with ctx_for("43north") as ctx:
        result = await dry_run(gem, board("43north", "43North"), ctx)
    assert result.status == "ok" and len(result.records) == 3 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert ctx.ops == ["JobBoardList"] + ["ExternalJobPostingQuery"] * 3
    r = next(r for r in result.records if "Senior Mechanical" in r.title)
    assert r.company == "43North"
    assert r.locations == ["New York, USA", "Buffalo, USA"]
    assert r.remote == "onsite"  # IN_OFFICE
    assert r.employment_type == "full_time"
    assert r.requisition_id == "R26"
    assert r.posted_at is not None and r.posted_at.year == 2026
    assert (r.salary.min, r.salary.max, r.salary.currency, r.salary.period) == (
        Decimal("90000"),
        Decimal("140000"),
        "USD",
        "year",
    )
    assert "Compensation" in r.description_text
    assert r.source_url.startswith("https://jobs.gem.com/43north/am9icG9zdDpS")


async def test_remote_board_without_pay() -> None:
    async with ctx_for("inspiresemi-com") as ctx:
        result = await dry_run(gem, board("inspiresemi-com", "Inspire Semiconductor"), ctx)
    by_req = {r.requisition_id: r for r in result.records}
    assert by_req["R42"].remote == "remote"
    assert by_req["R42"].location == "Remote, USA"
    assert by_req["R40"].remote == "hybrid"
    assert by_req["R40"].salary is None


async def test_empty_board_and_graphql_errors() -> None:
    async with ctx_for("43north", empty=True) as ctx:
        empty = await dry_run(gem, board("no-such-board-xyz123"), ctx)
    assert empty.status == "ok" and empty.listed == 0  # unknown boards look empty

    async with ctx_for("43north", errors=True) as ctx:
        broken = await dry_run(gem, board("43north"), ctx)
    assert broken.status == "failed" and broken.error_class == "IncompleteRun"


async def test_detail_errors_make_the_run_partial() -> None:
    async with ctx_for("43north", detail_errors=True) as ctx:
        result = await dry_run(gem, board("43north"), ctx)
    assert result.status == "partial" and result.detail_failures == 3
