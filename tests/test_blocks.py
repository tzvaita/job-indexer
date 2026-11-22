"""The shared block detector (CLAUDE.md section 7) and what a blocked run records."""

from __future__ import annotations

import httpx
import pytest

from indexer.connectors.bamboohr import BambooHRConnector
from indexer.connectors.base import SourceRef
from indexer.connectors.greenhouse import GreenhouseConnector
from indexer.pipeline import dry_run
from indexer.transport import FetchContext
from indexer.transport.blocks import block_reason

HTML = {"content-type": "text/html"}


def page(status: int, text: str = "", **headers: str) -> httpx.Response:
    return httpx.Response(status, headers={**HTML, **headers}, text=text)


CHALLENGES = [
    (httpx.Response(202, headers={"x-amzn-waf-action": "challenge"}), "AWS WAF challenge"),
    (page(403, **{"cf-mitigated": "challenge"}), "Cloudflare challenge"),
    (page(200, "<title>Just a moment...</title>"), "Cloudflare challenge"),
    (page(200, '<script src="/_Incapsula_Resource?x=1"></script>'), "Imperva challenge"),
    (page(403, "<title>Access Denied</title> Reference #18.2f"), "Akamai access denied"),
]


@pytest.mark.parametrize(("response", "reason"), CHALLENGES)
def test_challenge_pages(response: httpx.Response, reason: str) -> None:
    assert block_reason(response) == reason


def test_ordinary_pages_are_not_blocks() -> None:
    form = '<form><div class="g-recaptcha"></div></form>'  # a captcha widget alone isn't one
    assert block_reason(httpx.Response(200, headers=HTML, text=form)) is None
    big = "<title>Just a moment...</title>" + "x" * 30_000  # a real page that mentions it
    assert block_reason(httpx.Response(200, headers=HTML, text=big)) is None
    assert block_reason(httpx.Response(200, json={"jobs": []})) is None


def ctx_answering(response: httpx.Response) -> FetchContext:
    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=3,
                        transport=httpx.MockTransport(lambda request: response))  # fmt: skip


async def test_a_blocked_run_fails_as_blocked_without_retries() -> None:
    challenge = httpx.Response(202, headers={"x-amzn-waf-action": "challenge"})
    async with ctx_answering(challenge) as ctx:
        result = await dry_run(GreenhouseConnector(), SourceRef("greenhouse", "acme"), ctx)
    assert result.status == "failed" and result.error_class == "Blocked"
    assert ctx.requests == 1  # the same client would get the same answer


async def test_a_challenge_is_not_read_as_a_closed_careers_page() -> None:
    """BambooHR reads 403 as "careers page made private"; a 403 challenge must not be."""
    challenge = httpx.Response(403, headers={"cf-mitigated": "challenge", **HTML}, text="")
    async with ctx_answering(challenge) as ctx:
        result = await dry_run(BambooHRConnector(), SourceRef("bamboohr", "acme"), ctx)
    assert result.status == "failed" and result.error_class == "Blocked"
