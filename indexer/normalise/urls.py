"""URL canonicalising: strip tracking parameters so equal links compare equal."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_PARAMS = {
    "gclid",
    "fbclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "gh_src",  # Greenhouse source tag; gh_jid is the job ID and is kept
    "lever-source",
    "lever-origin",
}
TRACKING_PREFIXES = ("utm_",)


def canonical_url(url: str) -> str:
    """Lower-case scheme and host, drop fragment and tracking parameters, sort the rest."""
    parts = urlsplit(url.strip())
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in TRACKING_PARAMS and not k.lower().startswith(TRACKING_PREFIXES)
    ]
    query.sort()
    path = parts.path or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(query), ""))
