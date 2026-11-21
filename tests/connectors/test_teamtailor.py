"""Teamtailor connector against RSS feeds recorded live on 2026-11-21 (Polestar,
Birmingham Disability Resource Centre, Quintessential Brands)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.teamtailor import TeamtailorConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "teamtailor"
teamtailor = TeamtailorConnector()


def ctx_for(name: str | None, *, status: int = 200, text: str | None = None) -> FetchContext:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        body = text if text is not None else (FIXTURES / name).read_text() if name else ""
        return httpx.Response(status, text=body)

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
    return SourceRef(platform="teamtailor", identifier=name)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [
        ("https://polestar.teamtailor.com/jobs", "polestar"),
        ("https://kry-1719827697.teamtailor.com/jobs/123-x", "kry-1719827697"),
        ("bokio.teamtailor.com", "bokio"),
    ],
)
def test_detect(url: str, identifier: str) -> None:
    ref = teamtailor.detect(url)
    assert ref is not None and ref.identifier == identifier


@pytest.mark.parametrize(
    "url", ["https://www.teamtailor.com/", "https://careers.quintessentialbrands.com/jobs"]
)
def test_detect_rejects(url: str) -> None:
    assert teamtailor.detect(url) is None


async def test_polestar_feed() -> None:
    async with ctx_for("polestar.rss") as ctx:
        result = await dry_run(teamtailor, site("polestar"), ctx)
    assert result.status == "ok" and len(result.records) == 10 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert str(ctx.seen[0].url) == "https://polestar.teamtailor.com/jobs.rss"
    by_title = {r.title: r for r in result.records}
    benelux = by_title["Regional HR Business Partner | BeNeLux"]
    assert benelux.company == "Polestar"
    assert benelux.locations == ["Brussels, Belgium", "Beesd, Netherlands"]
    assert benelux.remote is None  # "none": not stated
    trainee = by_title["HR Trainee - Projects | UK"]
    assert trainee.remote == "onsite"
    assert (
        trainee.source_url == "https://polestar.teamtailor.com/jobs/8697867-hr-trainee-projects-uk"
    )
    assert trainee.apply_url == trainee.source_url + "/applications/new"
    assert trainee.posted_at is not None
    assert by_title["Product Cybersecurity Officer"].remote == "hybrid"
    assert by_title["Product Cybersecurity Officer"].location == "Göteborg, Sweden"


async def test_jobs_without_a_location_are_invalid() -> None:
    async with ctx_for("birminghamdrc.rss") as ctx:
        result = await dry_run(teamtailor, site("birminghamdisabilityresourcecentre"), ctx)
    assert result.status == "ok" and result.listed == 4
    assert len(result.records) == 2 and len(result.invalid) == 2  # trustee roles, no place
    r = result.records[0]
    assert r.company == "BIRMINGHAM DISABILITY RESOURCE CENTRE"  # the channel title
    assert r.location == "Birmingham, United Kingdom"
    assert "JOB OUTLINE" in r.description_text


async def test_custom_domain_links_are_kept() -> None:
    async with ctx_for("quintessential.rss") as ctx:
        result = await dry_run(teamtailor, site("quintessentialbrandsgroup-1639474746"), ctx)
    [r] = result.records
    assert r.source_url.startswith("https://careers.quintessentialbrands.com/jobs/")


async def test_unknown_site_and_bad_feed() -> None:
    async with ctx_for("not_found.html", status=404) as ctx:
        missing = await dry_run(teamtailor, site("no-such-company-xyz123"), ctx)
    assert missing.status == "failed" and missing.error_class == "SourceNotFound"

    async with ctx_for(None, text="<html><body>maintenance</body></html>") as ctx:
        broken = await dry_run(teamtailor, site("polestar"), ctx)
    assert broken.status == "failed" and broken.error_class == "IncompleteRun"
