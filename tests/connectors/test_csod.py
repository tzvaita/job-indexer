"""Cornerstone connector against responses recorded live on 2026-11-21: BLM Group (en-US,
65 adverts over three pages) and eWorkGroup (en-GB, six adverts with unfilled text). The
careers pages' anonymous tokens are replaced by TEST-TOKEN."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.csod import CsodConnector, _date
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "csod"
csod = CsodConnector()


def ctx_for(slug: str, *, refuse: int = 0) -> FetchContext:
    calls: list[tuple[int, str]] = []
    refused = [0]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            calls.append((0, "home"))
            return httpx.Response(200, text=(FIXTURES / f"{slug}_home.html").read_text())
        assert request.headers["authorization"] == "Bearer TEST-TOKEN"
        body = json.loads(request.content)
        calls.append((body["pageNumber"], body["cultureName"]))
        if body["pageNumber"] == 2 and refused[0] < refuse:
            refused[0] += 1
            return httpx.Response(401)
        return httpx.Response(
            200, text=(FIXTURES / f"{slug}_p{body['pageNumber']}.json").read_text()
        )

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.calls = calls  # type: ignore[attr-defined]
    return ctx


def test_detect() -> None:
    ref = csod.detect("https://blmgroup.csod.com/ux/ats/careersite/4/home?c=blmgroup")
    assert ref is not None and ref.identifier == "blmgroup/4"
    assert csod.detect("https://blmgroup.csod.com/") is None


def test_dates_follow_the_culture() -> None:
    assert _date("11/10/2026", "en-US").isoformat()[:10] == "2026-11-10"
    assert _date("19/11/2026", "en-GB").isoformat()[:10] == "2026-11-19"
    assert _date("31/02/2026", "en-GB") is None


async def test_blm_three_pages() -> None:
    async with ctx_for("blmgroup") as ctx:
        result = await dry_run(csod, SourceRef("csod", "blmgroup/4", company_name="BLM Group"), ctx)
    assert result.status == "ok" and result.listed == 65
    # Advert 7 is an open application ("Would you like to join us?") with no place.
    assert [i.external_id for i in result.invalid] == ["7"]
    assert all(result.coverage()[f] > 0.98 for f in REQUIRED_FIELDS)
    assert ctx.calls == [(0, "home"), (1, "en-US"), (2, "en-US"), (3, "en-US")]
    r = next(r for r in result.records if r.external_id == "951")
    assert r.title == "Project Manager"
    assert r.location == "Novi, MI, US"
    assert r.posted_at is not None and r.posted_at.isoformat()[:10] == "2026-11-10"
    assert (
        r.source_url
        == "https://blmgroup.csod.com/ux/ats/careersite/4/home/requisition/951?c=blmgroup"
    )
    assert "<" not in r.description_text


async def test_unfilled_text_is_read_again_in_us_english_then_left_invalid() -> None:
    async with ctx_for("eworkgroup") as ctx:
        result = await dry_run(
            csod, SourceRef("csod", "eworkgroup/4", company_name="eWorkGroup"), ctx
        )
    assert ctx.calls == [(0, "home"), (1, "en-GB"), (1, "en-US")]
    # Still "<<INTERNAL JOB DESCRIPTION>>" in US English: no description, so invalid.
    assert result.listed == 6 and result.invalid


async def test_a_refused_token_is_renewed_once() -> None:
    source = SourceRef("csod", "blmgroup/4", company_name="BLM Group")
    async with ctx_for("blmgroup", refuse=1) as ctx:
        result = await dry_run(csod, source, ctx, limit=1)
    assert result.status == "ok" and result.listed == 65
    assert [c for c in ctx.calls if c[1] == "home"] == [(0, "home"), (0, "home")]
    async with ctx_for("blmgroup", refuse=2) as ctx:
        result = await dry_run(csod, source, ctx, limit=1)
    assert result.status == "failed" and result.error_class == "IncompleteRun"
