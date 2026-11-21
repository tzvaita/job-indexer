"""Workable connector against widget responses recorded live on 2026-11-21 (ARBOC,
Blueground)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.workable import WorkableConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "workable"
workable = WorkableConnector()


def load(name: str):
    return json.loads((FIXTURES / name).read_text())


def ctx_for(body, *, status: int = 200) -> FetchContext:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)

    ctx = FetchContext(
        user_agent="t",
        rate_per_host=0,
        backoff_base=0,
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    )
    ctx.seen = requests  # type: ignore[attr-defined]
    return ctx


def account(name: str) -> SourceRef:
    return SourceRef(platform="workable", identifier=name)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [
        ("https://apply.workable.com/blueground", "blueground"),
        ("https://apply.workable.com/Blueground/j/6C6B4B42F5/", "blueground"),
        ("https://apply.workable.com/api/v1/widget/accounts/arboc?details=true", "arboc"),
        ("https://arboc.workable.com/", "arboc"),
    ],
)
def test_detect(url: str, identifier: str) -> None:
    ref = workable.detect(url)
    assert ref is not None and ref.identifier == identifier


@pytest.mark.parametrize(
    "url",
    [
        "https://apply.workable.com/",
        "https://apply.workable.com/j/6C6B4B42F5",
        "https://www.workable.com/",
    ],
)
def test_detect_rejects(url: str) -> None:
    assert workable.detect(url) is None


async def test_arboc_and_blueground_normalise() -> None:
    async with ctx_for(load("arboc_details.json")) as ctx:
        arboc = await dry_run(workable, account("arboc"), ctx)
    assert arboc.status == "ok" and len(arboc.records) == 3 and not arboc.invalid
    assert all(arboc.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert ctx.requests == 1 and ctx.seen[0].url.params["details"] == "true"
    r = next(r for r in arboc.records if r.external_id == "BF029408E5")
    assert r.title == "Electrical Design Engineer - CAD"
    assert r.company == "ARBOC"  # the account name from the response
    assert r.location == "Middlebury, Indiana, United States"
    assert r.employment_type == "full_time"
    assert r.remote is None  # telecommuting false: not stated as on site
    assert r.posted_at is not None and r.posted_at.date().isoformat() == "2026-10-13"
    assert r.source_url == "https://apply.workable.com/j/BF029408E5"
    assert r.apply_url == "https://apply.workable.com/j/BF029408E5/apply"

    async with ctx_for(load("blueground_details.json")) as ctx:
        blue = await dry_run(workable, account("blueground"), ctx)
    by_id = {r.external_id: r for r in blue.records}
    assert by_id["BA193E747D"].remote == "remote"
    assert by_id["BA193E747D"].location == "Brazil"  # no city or region given
    assert by_id["6C6B4B42F5"].location == "Vienna, Vienna, Austria"


async def test_rows_repeated_per_location_are_merged() -> None:
    body = copy.deepcopy(load("arboc_details.json"))
    second = copy.deepcopy(body["jobs"][0])
    second.update(city="Elkhart", state="Indiana")
    second["locations"] = [{"country": "United States", "countryCode": "US", "city": "Elkhart",
                            "region": "Indiana", "hidden": False}]  # fmt: skip
    body["jobs"].append(second)
    async with ctx_for(body) as ctx:
        result = await dry_run(workable, account("arboc"), ctx)
    assert result.listed == 3
    r = next(r for r in result.records if r.external_id == "BF029408E5")
    assert r.locations == ["Middlebury, Indiana, United States", "Elkhart, Indiana, United States"]


async def test_requirements_and_benefits_join_the_description() -> None:
    body = copy.deepcopy(load("arboc_details.json"))
    body["jobs"][0]["requirements"] = "<ul><li>CAD</li></ul>"
    body["jobs"][0]["benefits"] = "<p>Health cover</p>"
    async with ctx_for(body) as ctx:
        result = await dry_run(workable, account("arboc"), ctx)
    r = next(r for r in result.records if r.external_id == "BF029408E5")
    assert "<h3>Requirements</h3>" in r.description_html
    assert "Health cover" in r.description_text


async def test_unknown_account_empty_account_and_errors() -> None:
    async with ctx_for("Not Found", status=404) as ctx:
        missing = await dry_run(workable, account("workable"), ctx)
    assert missing.status == "failed" and missing.error_class == "SourceNotFound"

    async with ctx_for(load("empty_account.json")) as ctx:
        empty = await dry_run(workable, account("applicantsystem"), ctx)
    assert empty.status == "ok" and empty.listed == 0

    async with ctx_for("slow down", status=429) as ctx:
        limited = await dry_run(workable, account("arboc"), ctx)
    assert limited.status == "failed" and limited.error_class == "IncompleteRun"


async def test_real_repeated_rows_from_avomind() -> None:
    body = load("avomind_repeated.json")  # 38165AC2D5 appears twice: Munich and Berlin
    assert len(body["jobs"]) == 3
    async with ctx_for(body) as ctx:
        result = await dry_run(workable, account("avomind"), ctx)
    assert result.listed == 2 and not result.invalid
    r = next(r for r in result.records if r.external_id == "38165AC2D5")
    assert [loc.split(",")[0] for loc in r.locations] == ["Munich", "Berlin"]
