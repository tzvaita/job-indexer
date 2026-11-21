"""Location helpers. Geocoding and location keys for dedupe come in step 6."""

from __future__ import annotations

import re
from collections.abc import Iterable

_REMOTE = re.compile(r"\b(remote|anywhere|work from home|wfh|distributed)\b", re.IGNORECASE)
_SPACES = re.compile(r"\s+")


def clean_location(value: str | None) -> str:
    if not value:
        return ""
    return _SPACES.sub(" ", value).strip(" ,;-")


def unique_locations(values: Iterable[str | None]) -> list[str]:
    """Clean and de-duplicate (case-insensitive), keeping first-seen order."""
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        cleaned = clean_location(value)
        key = cleaned.casefold()
        if cleaned and key not in seen:
            seen.add(key)
            result.append(cleaned)
    return result


def mentions_remote(*texts: str | None) -> bool:
    """True when any location text says remote. False means "not stated", not "on-site"."""
    return any(t and _REMOTE.search(t) for t in texts)
