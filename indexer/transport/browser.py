"""Rung 5 (CLAUDE.md section 7): a headless browser, for pages that need JavaScript or
set their session in a JavaScript check. Playwright and Chromium, approved by Tenny on
2026-11-28.

Wrapped as an `httpx` transport like rung 2, so connectors and the fetch layer (rate
limits, retries, block detection, failure records) don't change:

- **GET** opens the URL in a fresh page and returns the rendered HTML (or the raw body
  when the answer isn't HTML). A JavaScript check that passes by itself (Cloudflare's
  "Just a moment…", AWS WAF's challenge: a short page that reloads) is waited out for up
  to `challenge_wait` seconds; one that stays is returned as is, and the block detector
  fails the run.
- **Other methods** (JSON and form POSTs) go through the browser context's request API,
  which shares its cookies, so they carry whatever session a page set.

Honest by design (rule 6): the indexer's own User-Agent is sent, nothing hides that the
browser is automated, and no captcha is solved.

Polite by design: images, fonts, media and stylesheets aren't loaded, nor are other sites'
requests (trackers, ad pixels), except the check services. A page still loads its own
scripts and background requests, which the fetch layer's rate limit doesn't pace: each
counted request is one page. They are counted (`take_extra`) and added to the run's
request count, so the dashboard shows the real load. Avature answered 406 to every
portal for a while after one unthrottled Delta run (156 pages, about 40 sub-requests
each, trackers included; 2026-11-28).

The browser follows redirects itself, so a GET reaches httpx as one answer with the
final page; `response.url` is still the requested URL.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from indexer.transport.blocks import RENDERED_HEADER

CHALLENGE_TITLES = ("just a moment", "attention required", "checking your browser")
_SKIP_RESOURCES = {"image", "font", "media", "stylesheet"}
# Other sites a page calls are skipped (trackers, ad pixels, CDNs) except the services
# that run the JavaScript checks themselves (AWS WAF's challenge script, Cloudflare's).
_CHECK_HOSTS = ("awswaf.com", "challenges.cloudflare.com")
# Hop-by-hop or recomputed: never copied into the httpx response or a request.
_DROP_HEADERS = {"content-length", "transfer-encoding", "connection", "content-encoding"}
_REQUEST_SKIP = _DROP_HEADERS | {"host", "user-agent", "accept-encoding"}


class BrowserTransport(httpx.AsyncBaseTransport):
    def __init__(
        self,
        user_agent: str,
        timeout: float = 30.0,
        challenge_wait: float = 15.0,
        launch_options: dict[str, Any] | None = None,
    ):
        self.user_agent = user_agent
        self.timeout = timeout
        self.challenge_wait = challenge_wait
        self.launch_options = launch_options or {}
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._lock = asyncio.Lock()
        self._extra_requests = 0

    async def _ensure(self) -> Any:
        async with self._lock:
            if self._context is None:
                from playwright.async_api import async_playwright

                self._playwright = await async_playwright().start()
                self._browser = await self._playwright.chromium.launch(
                    headless=True, **self.launch_options
                )
                self._context = await self._browser.new_context(
                    user_agent=self.user_agent, java_script_enabled=True
                )
                self._context.set_default_timeout(self.timeout * 1000)
                await self._context.route("**/*", self._filter)
                self._context.on("requestfinished", self._count)
        return self._context

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import TimeoutError as PlaywrightTimeout

        context = await self._ensure()
        try:
            if request.method == "GET":
                return await self._navigate(context, request)
            return await self._api_request(context, request)
        except PlaywrightTimeout as exc:
            raise httpx.ReadTimeout(str(exc), request=request) from exc
        except PlaywrightError as exc:
            raise httpx.ConnectError(str(exc), request=request) from exc

    async def _navigate(self, context: Any, request: httpx.Request) -> httpx.Response:
        page = await context.new_page()
        documents: list[Any] = []  # the main frame's document responses, in order

        def on_response(response: Any) -> None:
            if response.request.is_navigation_request() and response.frame == page.main_frame:
                documents.append(response)

        page.on("response", on_response)
        try:
            reply = await page.goto(str(request.url), wait_until="domcontentloaded")
            if reply is None:  # same-document navigation; not expected for a fresh page
                raise httpx.ConnectError("browser returned no response", request=request)
            kind = reply.headers.get("content-type", "")
            if "html" not in kind and kind:
                status, headers, body = reply.status, reply.headers, await reply.body()
            else:
                if _is_check(reply.headers, await page.title()):
                    reply = await self._wait_out_check(page, reply, documents)
                status, headers = reply.status, reply.headers
                body = (await page.content()).encode()
                headers = {
                    **headers,
                    "content-type": "text/html; charset=utf-8",
                    RENDERED_HEADER: "1",  # see blocks.py
                }
        finally:
            await page.close()
        return httpx.Response(
            status,
            headers=[(k, v) for k, v in headers.items() if k.lower() not in _DROP_HEADERS],
            content=body,
            request=request,
        )

    async def _wait_out_check(self, page: Any, first: Any, documents: list[Any]) -> Any:
        """Wait for a JavaScript check to pass by itself and load the real page. Returns the
        response of the page now shown: the real page, or the check if it never moved on
        (the block detector then fails the run)."""
        deadline = time.monotonic() + self.challenge_wait
        while time.monotonic() < deadline:
            await asyncio.sleep(0.5)
            latest = documents[-1] if documents else first
            if latest is first or _is_check(latest.headers, ""):
                continue
            try:
                await page.wait_for_load_state("domcontentloaded")
                if not _is_check({}, await page.title()):
                    return latest
            except Exception:  # navigating again mid-check: keep waiting
                continue
        return first

    async def _api_request(self, context: Any, request: httpx.Request) -> httpx.Response:
        headers = {k: v for k, v in request.headers.items() if k.lower() not in _REQUEST_SKIP}
        reply = await context.request.fetch(
            str(request.url),
            method=request.method,
            headers=headers,
            data=await request.aread() or None,
            max_redirects=0,  # httpx follows redirects, so each hop is rate-limited
            fail_on_status_code=False,
        )
        try:
            body = await reply.body()
            out_headers = [
                (h["name"], h["value"])
                for h in reply.headers_array
                if h["name"].lower() not in _DROP_HEADERS
            ]
            return httpx.Response(reply.status, headers=out_headers, content=body, request=request)
        finally:
            await reply.dispose()

    async def _filter(self, route: Any) -> None:
        request = route.request
        if request.resource_type in _SKIP_RESOURCES:
            await route.abort()
            return
        if request.is_navigation_request() and request.frame.parent_frame is None:
            await route.continue_()  # the page itself, counted by the fetch layer
            return
        page_url = request.frame.page.url if request.frame else ""
        host = urlsplit(request.url).netloc.lower()
        same_site = not page_url.startswith("http") or _site(request.url) == _site(page_url)
        if same_site or host.endswith(_CHECK_HOSTS):
            await route.continue_()
        else:
            await route.abort()

    def _count(self, request: Any) -> None:
        if request.is_navigation_request() and request.frame.parent_frame is None:
            return  # counted by the fetch layer
        self._extra_requests += 1

    def take_extra(self) -> int:
        """Sub-requests (scripts, background calls) made since the last call. Their
        bytes aren't measured: that would mean reading every body."""
        count, self._extra_requests = self._extra_requests, 0
        return count

    async def aclose(self) -> None:
        for closing in (self._context, self._browser):
            if closing is not None:
                try:
                    await closing.close()
                except Exception:  # already gone with the browser
                    pass
        if self._playwright is not None:
            await self._playwright.stop()
        self._playwright = self._browser = self._context = None


def _is_check(headers: dict[str, str], title: str) -> bool:
    """A JavaScript check page (Cloudflare, AWS WAF), told by its headers or title."""
    if headers.get("cf-mitigated", "").lower() == "challenge":
        return True
    if headers.get("x-amzn-waf-action", "").lower() == "challenge":
        return True
    return title.strip().lower().startswith(CHALLENGE_TITLES)


def _site(url: str) -> str:
    from indexer.transport.http import rate_key

    return rate_key(urlsplit(url).netloc)
