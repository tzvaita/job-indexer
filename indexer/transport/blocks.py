"""Recognise bot-challenge pages, including ones served as 2xx (CLAUDE.md section 7).

Conservative on purpose: only markers that belong to a challenge or block page, never to
an ordinary page. A captcha widget alone isn't one (application forms carry them).
"""

from __future__ import annotations

import re

import httpx

_CF_TITLE = re.compile(r"<title>\s*Just a moment\.\.\.\s*</title>", re.I)
_CF_SCRIPT = "/cdn-cgi/challenge-platform/"
# Set by the browser transport (rung 5) on pages it rendered. Cloudflare injects its
# challenge-platform script into ordinary pages too, which a browser keeps in the DOM;
# there the title and headers decide.
RENDERED_HEADER = "x-indexer-rendered"
_AKAMAI_DENY = re.compile(r"<title>\s*Access Denied\s*</title>.*Reference\s*#", re.I | re.S)
_INCAPSULA = "/_Incapsula_Resource"
# Challenge pages are small; a big page that merely mentions a marker is a real page.
SMALL_PAGE = 20_000


def block_reason(response: httpx.Response) -> str | None:
    """Why this response is a challenge or block page, or None if it isn't one."""
    headers = response.headers
    if "x-amzn-waf-action" in headers:
        return f"AWS WAF {headers['x-amzn-waf-action']}"
    if headers.get("cf-mitigated", "").lower() == "challenge":
        return "Cloudflare challenge"
    kind = headers.get("content-type", "")
    if "html" not in kind and kind:
        return None
    body = response.content[: SMALL_PAGE + 1]
    if len(body) > SMALL_PAGE:
        return None
    text = body.decode(response.encoding or "utf-8", errors="replace")
    if _CF_TITLE.search(text):
        return "Cloudflare challenge"
    if _CF_SCRIPT in text and headers.get(RENDERED_HEADER) != "1":
        return "Cloudflare challenge"
    if _INCAPSULA in text:
        return "Imperva challenge"
    if _AKAMAI_DENY.search(text):
        return "Akamai access denied"
    return None
