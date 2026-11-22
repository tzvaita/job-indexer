"""Rung 2 (CLAUDE.md section 7): requests with a browser's TLS fingerprint, for sites that
refuse plain clients but need no JavaScript.

Wraps `curl_cffi` (approved by Tenny, 2026-11-22) as an `httpx` transport, so connectors
and the fetch layer (rate limits, retries, block detection, failure records) don't change.
Only the TLS and HTTP/2 handshake imitates a browser; the User-Agent header stays the
indexer's own (rule 6: one honest user agent). Redirects are still followed by httpx.
"""

from __future__ import annotations

import httpx
from curl_cffi.requests import AsyncSession
from curl_cffi.requests import exceptions as curl_errors

IMPERSONATE = "chrome"
# curl_cffi adds a browser's default headers when asked; our own headers are sent as given.
_HOP_BY_HOP = {"content-length", "transfer-encoding", "connection", "content-encoding"}


class FingerprintTransport(httpx.AsyncBaseTransport):
    def __init__(self, timeout: float = 30.0, impersonate: str = IMPERSONATE):
        self.timeout = timeout
        self.impersonate = impersonate
        self._session: AsyncSession | None = None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self._session is None:
            self._session = AsyncSession(impersonate=self.impersonate)
        body = await request.aread()
        try:
            reply = await self._session.request(
                request.method,
                str(request.url),
                headers=dict(request.headers),
                content=body or None,
                timeout=self.timeout,
                allow_redirects=False,  # httpx follows them, so each hop is rate-limited
                default_headers=False,  # send our User-Agent, not a browser's
            )
        except curl_errors.Timeout as exc:
            raise httpx.ReadTimeout(str(exc), request=request) from exc
        except curl_errors.RequestException as exc:
            raise httpx.ConnectError(str(exc), request=request) from exc
        headers = [(k, v) for k, v in reply.headers.multi_items() if k.lower() not in _HOP_BY_HOP]
        return httpx.Response(
            reply.status_code,
            headers=headers,
            content=reply.content,  # already decoded by curl
            request=request,
        )

    async def aclose(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None
