"""Recruitee connector against responses recorded live on 2026-11-21 (IXON, Muto,
Orange Burkina)."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.recruitee import RecruiteeConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "recruitee"
recruitee = RecruiteeConnector()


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


def site(name: str) -> SourceRef:
    return SourceRef(platform="recruitee", identifier=name)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [
        ("https://ixonbv.recruitee.com/", "ixonbv"),
        ("https://IXONBV.recruitee.com/o/solution-engineer-nederland", "ixonbv"),
        ("muto.recruitee.com/api/offers/", "muto"),
    ],
)
def test_detect(url: str, identifier: str) -> None:
    ref = recruitee.detect(url)
    assert ref is not None and ref.identifier == identifier


@pytest.mark.parametrize(
    "url",
    ["https://recruitee.com/", "https://www.recruitee.com/", "https://vacancies.ixon.cloud/o/x"],
)
def test_detect_rejects(url: str) -> None:
    assert recruitee.detect(url) is None


async def test_ixon_workplace_flags_and_custom_domain_urls() -> None:
    async with ctx_for(load("ixonbv_sample.json")) as ctx:
        result = await dry_run(recruitee, site("ixonbv"), ctx)
    assert result.status == "ok" and len(result.records) == 5 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert str(ctx.seen[0].url) == "https://ixonbv.recruitee.com/api/offers/"
    by_id = {r.external_id: r for r in result.records}
    assert by_id["2829990"].remote == "onsite"
    assert by_id["2767314"].remote == "hybrid"
    assert by_id["2834321"].remote == "hybrid"  # hybrid and on site
    assert by_id["2813114"].remote == "remote"  # remote and hybrid
    r = by_id["2834321"]
    assert r.company == "IXON Cloud"
    assert r.title == "Solution Engineer Nederland"
    assert r.location == "Beugen, Noord-Brabant, Netherlands"
    assert r.employment_type == "temporary"  # "fulltime_fixed_term"
    assert r.source_url == "https://vacancies.ixon.cloud/o/solution-engineer-nederland"
    assert r.apply_url.endswith("/c/new")
    assert r.posted_at is not None and r.posted_at.isoformat() == "2026-11-19T16:51:14+00:00"
    assert r.salary is None  # currency and period set, but no amounts
    assert by_id["2826569"].employment_type == "internship"
    assert by_id["2813114"].employment_type == "full_time"  # "fulltime_permanent"


async def test_muto_salary_and_orange_locations() -> None:
    async with ctx_for(load("muto_offers.json")) as ctx:
        muto = await dry_run(recruitee, site("muto"), ctx)
    salaries = sorted((r.salary.min, r.salary.max, r.salary.currency, r.salary.period)
                      for r in muto.records)  # fmt: skip
    assert salaries == [
        (Decimal("1200"), None, "EUR", "month"),
        (Decimal("2729.89"), None, "EUR", "month"),
    ]

    async with ctx_for(load("orangeburkina_offers.json")) as ctx:
        orange = await dry_run(recruitee, site("orangeburkina"), ctx)
    [r] = orange.records
    # Four entries, one a near-duplicate with a trailing space: three places.
    assert r.locations == [
        "Ouagadougou, Centre, Burkina Faso",
        "Ouahigouya, Nord, Burkina Faso",
        "Bobo-Dioulasso, Centre-Ouest, Burkina Faso",
    ]


async def test_unknown_site_and_errors() -> None:
    async with ctx_for("Not Found", status=404) as ctx:
        missing = await dry_run(recruitee, site("no-such-company-xyz123"), ctx)
    assert missing.status == "failed" and missing.error_class == "SourceNotFound"

    async with ctx_for({"offers": []}) as ctx:
        empty = await dry_run(recruitee, site("ixonbv"), ctx)
    assert empty.status == "ok" and empty.listed == 0

    async with ctx_for({"error": "x"}, status=500) as ctx:
        broken = await dry_run(recruitee, site("ixonbv"), ctx)
    assert broken.status == "failed" and broken.error_class == "IncompleteRun"
