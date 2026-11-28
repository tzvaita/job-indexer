"""Rung 5: the headless-browser transport (Playwright) against a local test server, and
how browser sources are queued. Browser tests skip when Chromium isn't installed
(`uv run playwright install --only-shell chromium`)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from typer.testing import CliRunner

from indexer.cli import app as cli
from indexer.db import session_scope
from indexer.scheduler import BROWSER_QUEUE, browser_sources, make_fetch_context
from indexer.transport import FetchContext
from indexer.transport.http import Blocked
from tests.test_pipeline import add_source

UA = "JobIndexerBot/0.1 (+test)"

PAGES = {
    "/page": (
        200,
        "<html><head><title>Jobs</title></head><body><img src='/pixel.png'>"
        "<script>document.body.insertAdjacentHTML('beforeend', '<div id=js>rendered</div>')"
        "</script></body></html>",
    ),
    # A check that passes by itself: a reload after a second, like Cloudflare's.
    "/check": (
        200,
        "<html><head><title>Just a moment...</title></head><body>"
        "<script>setTimeout(() => { document.cookie = 'clearance=1; path=/';"
        " location.href = '/page' }, 1000)</script></body></html>",
    ),
    # AWS WAF's check: told by its header, not its title.
    "/waf": (
        202,
        "<html><head><title></title></head><body>"
        "<script>setTimeout(() => { location.href = '/page' }, 1000)</script></body></html>",
    ),
    "/stuck": (
        403,
        "<html><head><title>Just a moment...</title></head><body>"
        "<script src='/cdn-cgi/challenge-platform/x.js'></script></body></html>",
    ),
}


class Handler(BaseHTTPRequestHandler):
    seen: list[tuple[str, str, str]] = []  # method, path, user agent

    def log_message(self, *args: object) -> None:
        pass

    def _reply(self, status: int, body: bytes, kind: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        self.seen.append(("GET", self.path, self.headers.get("User-Agent", "")))
        if self.path == "/busy":  # its own script, a stylesheet and another site's tracker
            port = self.server.server_address[1]
            body = (
                "<html><head><title>Busy</title><link rel=stylesheet href='/style.css'>"
                "<script src='/own.js'></script>"
                f"<script src='http://localhost:{port}/tracker.js'></script></head>"
                "<body>busy</body></html>"
            ).encode()
            self._reply(200, body, "text/html")
        elif self.path in ("/own.js", "/tracker.js"):
            self._reply(200, b"window.x = 1;", "application/javascript")
        elif self.path == "/style.css":
            self._reply(200, b"body{}", "text/css")
        elif self.path == "/api.json":
            self._reply(200, b'{"jobs": [1, 2]}', "application/json")
        elif self.path == "/cf-404":  # an ordinary small page carrying Cloudflare's script
            body = b"<html><head><title>Not found</title></head><body>gone"
            body += (
                b"<script src='/cdn-cgi/challenge-platform/scripts/x.js'></script></body></html>"
            )
            self._reply(404, body, "text/html")
        elif self.path in PAGES:
            status, html = PAGES[self.path]
            extra = {"Set-Cookie": "sid=abc; Path=/"} if self.path == "/page" else None
            if self.path == "/stuck":
                extra = {"cf-mitigated": "challenge"}
            if self.path == "/waf":
                extra = {"x-amzn-waf-action": "challenge"}
            self._reply(status, html.encode(), "text/html; charset=utf-8", extra)
        else:
            self._reply(404, b"nope", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        self.seen.append(("POST", self.path, self.headers.get("User-Agent", "")))
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        answer = {
            "body": json.loads(body or b"null"),
            "cookie": self.headers.get("Cookie", ""),
            "content_type": self.headers.get("Content-Type", ""),
        }
        self._reply(200, json.dumps(answer).encode(), "application/json")


@pytest.fixture(scope="module")
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


@pytest.fixture(scope="module")
def chromium() -> None:
    from playwright.sync_api import Error, sync_playwright

    try:
        with sync_playwright() as p:
            p.chromium.launch(headless=True).close()
    except Error as exc:
        pytest.skip(f"Chromium not installed: {exc}")


def browser_ctx() -> FetchContext:
    return FetchContext(user_agent=UA, client="browser", max_attempts=1, rate_per_host=100)


async def test_renders_javascript_and_sends_our_user_agent(server: str, chromium: None) -> None:
    Handler.seen.clear()
    async with browser_ctx() as ctx:
        assert ctx.transport_rung == 5
        response = await ctx.get(f"{server}/page")
    assert response.status_code == 200
    assert '<div id="js">rendered</div>' in response.text
    gets = [s for s in Handler.seen if s[0] == "GET"]
    assert all(ua == UA for _, _, ua in gets)
    assert ("GET", "/pixel.png", UA) not in Handler.seen  # images aren't loaded


async def test_loads_only_its_own_scripts_and_counts_them(server: str, chromium: None) -> None:
    Handler.seen.clear()
    async with browser_ctx() as ctx:
        await ctx.get(f"{server}/busy")
        requests = ctx.requests
    paths = [path for _, path, _ in Handler.seen]
    assert "/own.js" in paths
    assert "/style.css" not in paths and "/tracker.js" not in paths
    assert requests == 2  # the page and its own script


async def test_waits_out_a_check_that_passes(server: str, chromium: None) -> None:
    async with browser_ctx() as ctx:
        response = await ctx.get(f"{server}/check")
    assert response.status_code == 200 and "rendered" in response.text


async def test_waits_out_a_check_told_by_its_header(server: str, chromium: None) -> None:
    async with browser_ctx() as ctx:
        response = await ctx.get(f"{server}/waf")
    assert response.status_code == 200 and "rendered" in response.text
    assert "x-amzn-waf-action" not in response.headers


async def test_a_check_that_stays_is_blocked(server: str, chromium: None) -> None:
    ctx = browser_ctx()
    async with ctx:
        ctx._client._transport.challenge_wait = 1.0  # noqa: SLF001
        with pytest.raises(Blocked):
            await ctx.get(f"{server}/stuck")
    assert "Cloudflare challenge" in ctx.failures[0].error


async def test_cloudflares_script_on_a_real_page_is_no_block(server: str, chromium: None) -> None:
    from indexer.transport.http import FetchError

    async with browser_ctx() as ctx:
        with pytest.raises(FetchError) as caught:
            await ctx.get(f"{server}/cf-404")
    assert caught.value.status == 404 and not isinstance(caught.value, Blocked)


async def test_json_comes_back_raw(server: str, chromium: None) -> None:
    async with browser_ctx() as ctx:
        assert await ctx.get_json(f"{server}/api.json") == {"jobs": [1, 2]}


async def test_posts_share_the_pages_cookies(server: str, chromium: None) -> None:
    Handler.seen.clear()
    async with browser_ctx() as ctx:
        await ctx.get(f"{server}/page")  # sets sid=abc
        answer = await ctx.post_json(f"{server}/search", {"q": "python"})
    assert answer["body"] == {"q": "python"}
    assert "sid=abc" in answer["cookie"]
    assert "application/json" in answer["content_type"]
    assert ("POST", "/search", UA) in Handler.seen


async def test_a_missing_page_is_a_fetch_error(server: str, chromium: None) -> None:
    from indexer.transport.http import FetchError

    async with browser_ctx() as ctx:
        with pytest.raises(FetchError) as caught:
            await ctx.get(f"{server}/gone")
    assert caught.value.status == 404


# --- configuration and queueing ------------------------------------------------------


def test_browser_sources_go_to_their_own_queue(db: str) -> None:
    from indexer.connectors.greenhouse import GreenhouseConnector

    plain = add_source("greenhouse", "plain")
    browser = add_source("greenhouse", "browsered")
    runner = CliRunner()
    result = runner.invoke(cli, ["transport", "set", "greenhouse:browsered", "browser"])
    assert result.exit_code == 0, result.output
    with session_scope() as session:
        assert browser_sources(session, [plain, browser]) == {browser}
    ctx = make_fetch_context(GreenhouseConnector(), source_id=browser, shared_limits=False)
    assert (ctx.client, ctx.transport_rung) == ("browser", 5)
    assert BROWSER_QUEUE == "browser"
