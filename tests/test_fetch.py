"""The shared fetch layer's form POST (used for ASP.NET WebForms paging postbacks)."""

from __future__ import annotations

from urllib.parse import parse_qs

import httpx
import pytest

from indexer.transport import FetchContext, FetchError


def ctx_for(handler, attempts: int = 3) -> FetchContext:
    return FetchContext(user_agent="JobIndexerBot/test", rate_per_host=0, backoff_base=0,
                        max_attempts=attempts, transport=httpx.MockTransport(handler))  # fmt: skip


async def test_post_form_sends_the_form_encoded_and_retries() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(503 if len(seen) == 1 else 200, text="ok")

    async with ctx_for(handler) as ctx:
        response = await ctx.post_form(
            "https://board.example/search", {"__EVENTTARGET": "Page", "ctl00$x": ""}
        )
    assert response.text == "ok" and len(seen) == 2
    request = seen[-1]
    assert request.method == "POST"
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert request.headers["user-agent"] == "JobIndexerBot/test"
    assert parse_qs(request.content.decode(), keep_blank_values=True) == {
        "__EVENTTARGET": ["Page"],
        "ctl00$x": [""],
    }
    assert ctx.requests == 2 and [f.status for f in ctx.failures] == [503]


async def test_a_failed_form_post_raises_and_is_recorded() -> None:
    async with ctx_for(lambda request: httpx.Response(500), attempts=1) as ctx:
        with pytest.raises(FetchError):
            await ctx.post_form("https://board.example/search", {"a": "b"})
    assert [f.status for f in ctx.failures] == [500]
