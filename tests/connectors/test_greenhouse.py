"""Greenhouse connector against responses recorded live on 2026-11-13."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.greenhouse import GreenhouseConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "greenhouse"
API = "https://boards-api.greenhouse.io/v1/boards"
gh = GreenhouseConnector()


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def mock_ctx(routes: dict[str, tuple[int, dict]]) -> FetchContext:
    """FetchContext whose requests are answered from `routes` (path -> (status, body))."""

    def handler(request: httpx.Request) -> httpx.Response:
        status, body = routes.get(request.url.path, (404, {"status": 404, "error": "Not found"}))
        return httpx.Response(status, json=body)

    return FetchContext(
        user_agent="test", rate_per_host=0, backoff_base=0, transport=httpx.MockTransport(handler)
    )


def board(slug: str) -> SourceRef:
    return SourceRef(platform="greenhouse", identifier=slug)


# --- detect -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "slug"),
    [
        ("https://job-boards.greenhouse.io/discord", "discord"),
        ("https://job-boards.greenhouse.io/discord/jobs/8917177002", "discord"),
        ("https://boards.greenhouse.io/Stripe", "stripe"),
        ("https://boards.greenhouse.io/embed/job_board?for=figma", "figma"),
        ("https://boards-api.greenhouse.io/v1/boards/gitlab/jobs?content=true", "gitlab"),
        ("job-boards.greenhouse.io/airbnb", "airbnb"),
    ],
)
def test_detect_recognises_greenhouse_urls(url: str, slug: str) -> None:
    ref = gh.detect(url)
    assert ref is not None
    assert ref.identifier == slug
    assert ref.url == f"https://job-boards.greenhouse.io/{slug}"


@pytest.mark.parametrize(
    "url",
    [
        "https://jobs.lever.co/discord",
        "https://boards.greenhouse.io/",
        "https://boards.greenhouse.io/embed/job_board",
        # custom domain: fingerprinting not built yet
        "https://stripe.com/jobs/search?gh_jid=8181024",
    ],
)
def test_detect_rejects_other_urls(url: str) -> None:
    assert gh.detect(url) is None


# --- normalise ----------------------------------------------------------------


async def test_full_board_normalises_with_all_required_fields() -> None:
    ctx = mock_ctx({"/v1/boards/discord/jobs": (200, load("discord_jobs.json"))})
    async with ctx:
        result = await dry_run(gh, board("discord"), ctx, details=False)
    assert result.status == "ok" and result.complete
    assert result.listed == len(result.records) == 25
    assert result.invalid == []
    coverage = result.coverage()
    assert all(coverage[f] == 1.0 for f in REQUIRED_FIELDS)
    assert coverage["posted_at"] == 1.0
    assert coverage["requisition_id"] == 1.0


async def test_record_fields_for_known_job() -> None:
    ctx = mock_ctx(
        {
            "/v1/boards/discord/jobs": (200, load("discord_jobs.json")),
            "/v1/boards/discord/jobs/8917177002": (200, load("discord_job_8917177002_pay.json")),
        }
    )
    async with ctx:
        result = await dry_run(gh, board("discord"), ctx, details=True, limit=1)
    r = result.records[0]
    assert r.external_id == "8917177002"
    assert r.title == "Associate Commercial Counsel"
    assert r.company == "Discord"
    assert r.location == "San Francisco Bay Area or Remote (U.S.)"
    assert "San Francisco, California, United States" in r.locations
    assert r.remote == "remote"
    assert r.requisition_id == "R-107469"
    assert r.posted_at is not None and r.posted_at.isoformat().startswith("2026-11-03T11:27:16")
    assert r.source_url == "https://job-boards.greenhouse.io/discord/jobs/8917177002"
    assert r.apply_url == "https://job-boards.greenhouse.io/discord/jobs/8917177002"
    # The API returns entity-escaped HTML; we store real HTML and clean text.
    assert r.description_html.startswith("<div")
    assert "&lt;" not in r.description_html
    assert (
        "<" not in r.description_text
        and "Discord has a highly engaged community" in r.description_text
    )
    assert r.salary is not None
    assert (r.salary.min, r.salary.max, r.salary.currency) == (
        Decimal("200000"),
        Decimal("225000"),
        "USD",
    )
    assert r.salary.period is None  # the blurb never states the period; don't guess
    # limit=1 means a real run could not close anything from this result
    assert result.complete is False


async def test_job_without_published_pay_has_no_salary() -> None:
    jobs = load("discord_jobs.json")
    jobs["jobs"] = [j for j in jobs["jobs"] if j["id"] == 8933480002]
    jobs["meta"]["total"] = 1
    ctx = mock_ctx(
        {
            "/v1/boards/discord/jobs": (200, jobs),
            "/v1/boards/discord/jobs/8933480002": (200, load("discord_job_8933480002_nopay.json")),
        }
    )
    async with ctx:
        result = await dry_run(gh, board("discord"), ctx)
    assert result.records[0].salary is None


async def test_multi_office_and_employer_hosted_apply_url() -> None:
    ctx = mock_ctx({"/v1/boards/stripe/jobs": (200, load("stripe_jobs_sample.json"))})
    async with ctx:
        result = await dry_run(gh, board("stripe"), ctx, details=False)
    first = next(r for r in result.records if r.external_id == "8181024")
    assert first.apply_url == "https://stripe.com/jobs/search?gh_jid=8181024"
    assert first.source_url == "https://job-boards.greenhouse.io/stripe/jobs/8181024"
    assert first.location == "Chicago, Seattle, NYC, San Francisco, Remote"
    assert len(first.locations) > 1
    assert first.remote == "remote"


# --- failures -----------------------------------------------------------------


async def test_unknown_board_fails_the_run() -> None:
    ctx = mock_ctx({})  # every path 404s, like Greenhouse does for unknown slugs
    async with ctx:
        result = await dry_run(gh, board("no-such-board-zz9"), ctx)
    assert result.status == "failed" and not result.complete
    assert result.error_class == "SourceNotFound"
    assert len(ctx.failures) == 1 and ctx.failures[0].status == 404


async def test_total_mismatch_is_incomplete() -> None:
    payload = load("stripe_jobs_sample.json")
    payload["meta"]["total"] = 99
    ctx = mock_ctx({"/v1/boards/stripe/jobs": (200, payload)})
    async with ctx:
        result = await dry_run(gh, board("stripe"), ctx, details=False)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


async def test_detail_failure_makes_run_partial() -> None:
    ctx = mock_ctx(
        {
            "/v1/boards/discord/jobs": (200, load("discord_jobs.json")),
            # no detail routes: every detail request 404s
        }
    )
    async with ctx:
        result = await dry_run(gh, board("discord"), ctx, details=True, limit=2)
    assert result.status == "partial"
    assert result.detail_failures == 2
    assert len(result.records) == 2  # the listing data is still usable


async def test_server_errors_are_retried_then_recorded() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    ctx = FetchContext(
        user_agent="t",
        rate_per_host=0,
        backoff_base=0,
        max_attempts=3,
        transport=httpx.MockTransport(handler),
    )
    async with ctx:
        result = await dry_run(gh, board("discord"), ctx)
    assert calls == 3
    assert result.status == "failed" and result.error_class == "FetchError"
    assert [f.attempt for f in ctx.failures] == [1, 2, 3]
