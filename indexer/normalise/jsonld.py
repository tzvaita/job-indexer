"""schema.org `JobPosting` in JSON-LD (Google's job posting guidelines).

Used by connectors that read job pages (Personio's fallback today; the job board
connectors in build step 8). Parsing is tolerant: pages often carry several JSON-LD
blocks, `@graph` wrappers, lists, or slightly broken JSON.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from parsel import Selector

from indexer.normalise.employment import employment_type
from indexer.normalise.location import unique_locations
from indexer.normalise.salary import guess_period
from indexer.records import EmploymentType, RemoteStatus, Salary

_TRAILING_COMMA = re.compile(r",\s*([}\]])")


def job_postings(markup: str) -> list[dict[str, Any]]:
    """Every JobPosting object in the page's JSON-LD blocks, in page order."""
    found: list[dict[str, Any]] = []
    for block in (
        Selector(text=markup).xpath('//script[@type="application/ld+json"]/text()').getall()
    ):
        data = _loads(block)
        if data is not None:
            found.extend(_postings_in(data))
    return found


def item_list_urls(markup: str) -> list[str]:
    """The `url` of every `ListItem` in the page's JSON-LD `ItemList`s (career pages that
    render their links with JavaScript, such as Deel's, list the jobs this way)."""
    urls: list[str] = []

    def walk(data: Any) -> None:
        if isinstance(data, list):
            for item in data:
                walk(item)
        elif isinstance(data, dict):
            if "@graph" in data:
                walk(data["@graph"])
            for item in data.get("itemListElement") or []:
                if not isinstance(item, dict):
                    continue
                inner = item.get("item")  # a ListItem's `item` is a URL or a Thing
                url = item.get("url") or (inner.get("url") if isinstance(inner, dict) else inner)
                if isinstance(url, str) and url:
                    urls.append(url)

    for block in (
        Selector(text=markup).xpath('//script[@type="application/ld+json"]/text()').getall()
    ):
        walk(_loads(block))
    return urls


def _loads(text: str) -> Any:
    text = text.strip()
    for candidate in (text, _TRAILING_COMMA.sub(r"\1", text)):
        try:
            # strict=False: some sites put raw newlines inside strings (Recooty).
            return json.loads(candidate, strict=False)
        except ValueError:
            continue
    return None


def _postings_in(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [p for item in data for p in _postings_in(item)]
    if not isinstance(data, dict):
        return []
    if "@graph" in data:
        return _postings_in(data["@graph"])
    kind = data.get("@type")
    kinds = kind if isinstance(kind, list) else [kind]
    return [data] if "JobPosting" in kinds else []


def _text(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("name") or value.get("@value") or "")
    return str(value or "")


# Address parts some sites fill in when empty (CareerSiteCloud "-", ejobsite "0").
_PLACEHOLDERS = {"-", "--", "0", "n/a", "na", "none", "null"}


def locations(posting: dict[str, Any]) -> list[str]:
    """'Locality, Region, Country' for each jobLocation."""
    places = posting.get("jobLocation") or []
    if isinstance(places, dict):
        places = [places]
    result = []
    for place in places:
        if not isinstance(place, dict):
            continue
        address = place.get("address") or {}
        if isinstance(address, str):
            result.append(address)
            continue
        parts = [
            _text(address.get(k)).strip()
            for k in ("addressLocality", "addressRegion", "addressCountry")
        ]
        kept: list[str] = []
        for part in parts:
            if not part or part.lower() in _PLACEHOLDERS:
                continue
            # "South Darenth, Kent" then region "Kent": don't repeat a part already given.
            given = {t.strip().lower() for k in kept for t in k.split(",")}
            if part.lower() not in given:
                kept.append(part)
        result.append(", ".join(kept))
    return unique_locations(result)


def remote_status(posting: dict[str, Any]) -> RemoteStatus | None:
    kind = posting.get("jobLocationType")
    kinds = kind if isinstance(kind, list) else [kind]
    return RemoteStatus.REMOTE if "TELECOMMUTE" in kinds else None


def job_employment_type(posting: dict[str, Any]) -> EmploymentType | None:
    """The first listed type (`["FULL_TIME", "PART_TIME"]` gives full time)."""
    value = posting.get("employmentType")
    if isinstance(value, list):
        value = next((v for v in value if v), None)
    return employment_type(str(value)) if value else None


def parse_date(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _amount(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def salary(posting: dict[str, Any]) -> Salary | None:
    base = posting.get("baseSalary")
    if not isinstance(base, dict):
        return None
    value = base.get("value")
    if isinstance(value, dict):
        low = _amount(value.get("minValue"))
        high = _amount(value.get("maxValue"))
        if low is None and high is None:
            low = high = _amount(value.get("value"))
        unit = value.get("unitText") or base.get("unitText")
    else:
        low = high = _amount(value)
        unit = base.get("unitText")
    if low is None and high is None:
        return None
    currency = str(base.get("currency") or "").upper() or None
    return Salary(
        min=low,
        max=high,
        currency=currency if currency and len(currency) == 3 else None,
        period=guess_period(str(unit or "")),
        raw=None,
    )


def company_name(posting: dict[str, Any]) -> str:
    return " ".join(_text(posting.get("hiringOrganization")).split())
