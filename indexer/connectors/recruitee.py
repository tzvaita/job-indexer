"""Recruitee career sites. See docs/connectors/recruitee.md."""

from __future__ import annotations

import html
import re
from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    employment_type,
    guess_period,
    html_to_text,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus, Salary
from indexer.transport import FetchContext, FetchError

_SUBDOMAIN = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _base(company: str) -> str:
    return f"https://{company}.recruitee.com"


class RecruiteeConnector(PublicFeedConnector):
    platform: ClassVar[str] = "recruitee"
    name: ClassVar[str] = "Recruitee"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # salary.min/max, when the employer fills them
        "employment_type": True,  # employment_type_code
        "remote": True,  # remote / hybrid / on_site flags
        "posted_at": True,  # published_at
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = False  # descriptions are in the list

    def detect(self, url: str) -> SourceRef | None:
        """`{company}.recruitee.com`. Custom career domains are not recognised."""
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(".recruitee.com") or host.count(".") != 2:
            return None
        company = host.split(".")[0]
        if company in {"www", "api", "app", "careers"} or not _SUBDOMAIN.match(company):
            return None
        return SourceRef(platform=self.platform, identifier=company, url=_base(company))

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """One request lists every published offer. No paging, no total."""
        try:
            body = await ctx.get_json(f"{_base(source.identifier)}/api/offers/")
        except FetchError as exc:
            if exc.status == 404:
                raise SourceNotFound(f"no Recruitee site '{source.identifier}'") from exc
            raise IncompleteRun(f"offers request failed: {exc}") from exc
        offers = body.get("offers") if isinstance(body, dict) else None
        if not isinstance(offers, list):
            raise IncompleteRun("unexpected response shape: no offers list")
        for offer in offers:
            offer_id = str(offer.get("id") or "")
            if not offer_id:
                raise IncompleteRun("offer without id")
            if offer.get("status", "published") != "published":
                continue
            yield RawJob(source=source, external_id=offer_id, data=offer)

    def normalise(self, raw: RawJob) -> JobRecord:
        offer = raw.data
        description_html = _description_html(offer)
        places = [_place(loc) for loc in offer.get("locations") or []]
        locations = unique_locations([*places, offer.get("location")])
        fallback = f"{_base(raw.source.identifier)}/o/{offer.get('slug') or raw.external_id}"
        source_url = offer.get("careers_url") or fallback
        return JobRecord(
            external_id=raw.external_id,
            title=offer.get("title") or "",
            company=offer.get("company_name") or raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=clean_location(offer.get("location")) or (locations[0] if locations else ""),
            locations=locations,
            source_url=source_url,
            apply_url=canonical_url(offer.get("careers_apply_url") or f"{source_url}/c/new"),
            salary=_salary(offer.get("salary") or {}),
            employment_type=employment_type(offer.get("employment_type_code")),
            remote=_remote(offer),
            posted_at=_parse_time(offer.get("published_at") or offer.get("created_at")),
        )


def _place(loc: dict[str, Any]) -> str:
    parts = [(loc.get(k) or "").strip() for k in ("city", "state", "country")]
    if not parts[0]:
        parts[0] = (loc.get("name") or "").strip()
    return clean_location(", ".join(p for p in parts if p))


def _description_html(offer: dict[str, Any]) -> str:
    parts = [(offer.get("description") or "").strip()]
    requirements = (offer.get("requirements") or "").strip()
    if requirements and html_to_text(requirements):
        parts.append(f"<h3>{html.escape('Requirements')}</h3>\n{requirements}")
    return "\n".join(p for p in parts if p)


def _remote(offer: dict[str, Any]) -> RemoteStatus | None:
    """Several flags can be set at once; the most flexible arrangement offered wins."""
    if offer.get("remote") is True:
        return RemoteStatus.REMOTE
    if offer.get("hybrid") is True:
        return RemoteStatus.HYBRID
    if offer.get("on_site") is True:
        return RemoteStatus.ONSITE
    return None


def _amount(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _salary(salary: dict[str, Any]) -> Salary | None:
    low, high = _amount(salary.get("min")), _amount(salary.get("max"))
    if low is None and high is None:
        return None
    currency = (salary.get("currency") or "").upper() or None
    period = salary.get("period") or ""
    shown = "–".join(str(v) for v in (low, high) if v is not None)
    return Salary(
        min=low,
        max=high,
        currency=currency if currency and len(currency) == 3 else None,
        period=guess_period(period),  # "month", "year", "hour"
        raw=f"{shown} {currency or ''} per {period}".strip() if period else shown,
    )


def _parse_time(value: Any) -> datetime | None:
    """'2026-11-19 16:51:14 UTC'"""
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace(" UTC", "+00:00"))
    except ValueError:
        return None
