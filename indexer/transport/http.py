"""Shared fetch layer. Every connector request goes through FetchContext.

It applies the user agent, per-domain rate limits (see `rate_key`) and retries, and records each
failed attempt. The pipeline writes those attempts to `fetch_failures`.

Rate limits: runs that write to the database use the Postgres-backed limiter in
ratelimit.py, so every worker and CLI process shares one budget per host. Dry runs
and tests use the in-process HostRateLimiter.
"""

from __future__ import annotations

import asyncio
import random
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx

from indexer.transport.blocks import block_reason

RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER = 60.0


class FetchError(Exception):
    """A request failed after all attempts (or with a status that is not retried)."""

    def __init__(self, url: str, status: int | None, message: str):
        super().__init__(f"{message} ({status or 'no response'}) for {url}")
        self.url = url
        self.status = status
        self.message = message


class Blocked(FetchError):
    """A challenge or block page (CLAUDE.md section 7). Carries no status, so no connector
    reads it as "not found"; the run fails and a person decides on escalation."""


@dataclass
class FetchFailure:
    url: str
    status: int | None
    error: str
    attempt: int
    at: datetime


_IP = re.compile(r"^[\d.:\[\]]+$")


def rate_key(host: str) -> str:
    """The unit a rate limit applies to: the registrable domain, not the host.

    Many platforms put every customer on its own subdomain behind one front end
    (`{tenant}.wd1.myworkdayjobs.com`, `{company}.recruitee.com`), and bot protection
    counts requests across all of them. So `a.wd1.myworkdayjobs.com` and
    `b.wd5.myworkdayjobs.com` share one budget, `myworkdayjobs.com`. (Every platform so
    far is on a two-label domain; a public-suffix list would be needed for `.co.uk`.)
    """
    host = host.lower().split(":")[0] if not host.startswith("[") else host.lower()
    if _IP.match(host):
        return host
    labels = host.split(".")
    return ".".join(labels[-2:]) if len(labels) > 2 else host


class RateLimiter(Protocol):
    async def acquire(self, host: str) -> None: ...


class HostRateLimiter:
    """In-process per-host limiter, for dry runs and tests (one process only)."""

    def __init__(self, rate_per_host: float):
        self.interval = 1.0 / rate_per_host if rate_per_host > 0 else 0.0
        self._next: dict[str, float] = {}
        self._lock = asyncio.Lock()

    async def acquire(self, host: str) -> None:
        if not self.interval:
            return
        async with self._lock:
            now = time.monotonic()
            slot = max(now, self._next.get(host, now))
            self._next[host] = slot + self.interval
        if slot > now:
            await asyncio.sleep(slot - now)


@dataclass
class FetchContext:
    user_agent: str
    rate_per_host: float = 2.0
    timeout: float = 30.0
    max_attempts: int = 3
    backoff_base: float = 1.0
    transport: httpx.AsyncBaseTransport | None = None  # tests inject a MockTransport
    transport_rung: int = 1
    # "http" (rung 1), "fingerprint" (rung 2: a browser's TLS fingerprint via curl_cffi) or
    # "browser" (rung 5: headless Chromium via Playwright).
    # Chosen by configuration, never switched automatically (CLAUDE.md section 7).
    client: str = "http"
    limiter: RateLimiter | None = None  # default: in-process, at rate_per_host

    requests: int = 0
    bytes: int = 0
    failures: list[FetchFailure] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._limiter = self.limiter or HostRateLimiter(self.rate_per_host)
        self._client: httpx.AsyncClient | None = None
        self._transport_in_use: httpx.AsyncBaseTransport | None = None

    async def __aenter__(self) -> FetchContext:
        transport = self.transport
        if transport is None and self.client == "fingerprint":
            from indexer.transport.fingerprint import FingerprintTransport

            transport = FingerprintTransport(timeout=self.timeout)
            self.transport_rung = max(self.transport_rung, 2)
        elif transport is None and self.client == "browser":
            from indexer.transport.browser import BrowserTransport

            transport = BrowserTransport(user_agent=self.user_agent, timeout=self.timeout)
            self.transport_rung = max(self.transport_rung, 5)
        self._transport_in_use = transport
        self._client = httpx.AsyncClient(
            headers={"User-Agent": self.user_agent, "Accept": "application/json, */*"},
            timeout=self.timeout,
            follow_redirects=True,
            transport=transport,
        )
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._client is not None:
            await self._client.aclose()

    async def get(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        *,
        allow: frozenset[int] = frozenset(),
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """GET with rate limiting and retries. Raises FetchError on final failure.

        Statuses in `allow` are returned instead of raised (and not recorded as failures),
        for callers that need to read an error page.
        """
        return await self.request("GET", url, params=params, allow=allow, headers=headers)

    async def post_json(
        self,
        url: str,
        payload: Any,
        *,
        headers: dict[str, str] | None = None,
    ) -> Any:
        """POST a JSON body and decode the JSON answer (GraphQL, search APIs).

        Retried like GET. Only use it for read-only queries that are safe to repeat.
        """
        response = await self.request("POST", url, json=payload, headers=headers)
        try:
            return response.json()
        except ValueError as exc:
            self._record(url, response.status_code, "invalid JSON", 1)
            raise FetchError(url, response.status_code, "invalid JSON") from exc

    async def post_form(
        self,
        url: str,
        data: dict[str, str],
        *,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """POST an HTML form (ASP.NET WebForms paging postbacks, say).

        Retried like GET. Only use it for read-only forms that are safe to repeat.
        """
        return await self.request("POST", url, data=data, headers=headers)

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        data: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        allow: frozenset[int] = frozenset(),
    ) -> httpx.Response:
        """One request with rate limiting and retries. Raises FetchError on final failure.

        `data` is sent form-encoded (an HTML form's POST), `json` as a JSON body."""
        assert self._client is not None, "use FetchContext as an async context manager"
        host = rate_key(urlsplit(url).netloc)
        last_status: int | None = None
        last_error = ""
        for attempt in range(1, self.max_attempts + 1):
            await self._limiter.acquire(host)
            self.requests += 1
            retry_after: float | None = None
            try:
                response = await self._client.request(
                    method, url, params=params, json=json, data=data, headers=headers
                )
            except httpx.HTTPError as exc:
                last_status, last_error = None, f"{type(exc).__name__}: {exc}"
            else:
                take_extra = getattr(self._transport_in_use, "take_extra", None)
                if take_extra is not None:  # a browser page's own scripts and calls
                    self.requests += take_extra()
                self.bytes += len(response.content)
                blocked = block_reason(response)
                if blocked:
                    # A challenge isn't retried: the same client gets the same answer.
                    reason = f"blocked: {blocked} (HTTP {response.status_code})"
                    self._record(str(response.url), response.status_code, reason, attempt)
                    raise Blocked(url, None, reason)
                if response.is_success or response.status_code in allow:
                    return response
                last_status = response.status_code
                last_error = f"HTTP {response.status_code}"
                if response.status_code not in RETRY_STATUSES:
                    self._record(str(response.url), last_status, last_error, attempt)
                    raise FetchError(url, last_status, last_error)
                retry_after = _parse_retry_after(response.headers.get("Retry-After"))
            self._record(url, last_status, last_error, attempt)
            if attempt < self.max_attempts:
                delay = (
                    retry_after
                    if retry_after is not None
                    else (
                        self.backoff_base * 2 ** (attempt - 1)
                        + random.uniform(0, self.backoff_base)
                    )
                )
                await asyncio.sleep(delay)
        raise FetchError(url, last_status, last_error)

    async def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        *,
        headers: dict[str, str] | None = None,
    ) -> Any:
        response = await self.get(url, params=params, headers=headers)
        try:
            return response.json()
        except ValueError as exc:
            self._record(url, response.status_code, "invalid JSON", 1)
            raise FetchError(url, response.status_code, "invalid JSON") from exc

    def _record(self, url: str, status: int | None, error: str, attempt: int) -> None:
        self.failures.append(FetchFailure(url, status, error, attempt, datetime.now(UTC)))


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return min(float(value), MAX_RETRY_AFTER)
    except ValueError:
        return None
