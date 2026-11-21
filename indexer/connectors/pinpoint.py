"""Pinpoint career sites. See docs/connectors/pinpoint.md."""

from __future__ import annotations

import html
import re
from collections.abc import AsyncIterator
from decimal import Decimal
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
    jsonld,
    looks_like_placeholder,
)
from indexer.records import JobRecord, RemoteStatus, Salary
from indexer.transport import FetchContext, FetchError

_SUBDOMAIN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_WORKPLACE = {
    "remote": RemoteStatus.REMOTE,
    "hybrid": RemoteStatus.HYBRID,
    "onsite": RemoteStatus.ONSITE,
}
# Description sections in reading order, with the field holding each one's heading.
SECTIONS = (
    ("description", None),
    ("key_responsibilities", "key_responsibilities_header"),
    ("skills_knowledge_expertise", "skills_knowledge_expertise_header"),
    ("benefits", "benefits_header"),
)


def _base(company: str) -> str:
    return f"https://{company}.pinpointhq.com"


class PinpointConnector(PublicFeedConnector):
    platform: ClassVar[str] = "pinpoint"
    name: ClassVar[str] = "Pinpoint"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # when compensation_visible
        "employment_type": True,
        "remote": True,  # workplace_type
        "posted_at": True,  # only on the job page (JSON-LD datePosted)
        "requisition_id": True,  # job.requisition_id
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = True  # the job page, for the posting date only

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(".pinpointhq.com") or host.count(".") != 2:
            return None
        company = host.split(".")[0]
        if company in {"www", "app", "api", "help"} or not _SUBDOMAIN.match(company):
            return None
        return SourceRef(platform=self.platform, identifier=company, url=_base(company))

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """One request lists every posting with its description. No paging, no total."""
        try:
            body = await ctx.get_json(f"{_base(source.identifier)}/postings.json")
        except FetchError as exc:
            if exc.status == 404:
                raise SourceNotFound(f"no Pinpoint site '{source.identifier}'") from exc
            raise IncompleteRun(f"postings request failed: {exc}") from exc
        postings = body.get("data") if isinstance(body, dict) else None
        if not isinstance(postings, list):
            raise IncompleteRun("unexpected response shape: no data list")
        filler = sum(
            looks_like_placeholder(html_to_text(posting.get("description") or ""))
            for posting in postings
        )
        if postings and filler * 2 >= len(postings):
            # Pinpoint fills unused accounts with sample jobs ("Head of DEI - UK" in
            # hipster ipsum). Such a board isn't a real employer's job list.
            raise SourceNotFound(
                f"Pinpoint site '{source.identifier}' shows only placeholder sample jobs"
            )
        for posting in postings:
            posting_id = str(posting.get("id") or "")
            if not posting_id:
                raise IncompleteRun("posting without id")
            yield RawJob(source=source, external_id=posting_id, data=posting)

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        """The posting date is only on the job page; keep just its dates."""
        url = raw.data.get("url")
        if not url:
            raw.detail = {}
            return raw
        response = await ctx.get(url)
        found = jsonld.job_postings(response.text)
        page = found[0] if found else {}
        raw.detail = {k: page[k] for k in ("datePosted", "validThrough") if page.get(k)}
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        posting = raw.data
        detail = raw.detail or {}
        description_html = _description_html(posting)
        location = _location(posting.get("location") or {})
        url = posting.get("url") or f"{_base(raw.source.identifier)}{posting.get('path') or ''}"
        return JobRecord(
            external_id=raw.external_id,
            title=posting.get("title") or "",
            # The postings API has no company name; it comes from the source row.
            company=raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=location,
            locations=[location] if location else [],
            source_url=url,
            apply_url=canonical_url(f"{url.rstrip('/')}/applications/new"),
            salary=_salary(posting),
            employment_type=employment_type(
                posting.get("employment_type") or posting.get("employment_type_text")
            ),
            remote=_WORKPLACE.get((posting.get("workplace_type") or "").lower()),
            posted_at=jsonld.parse_date(detail.get("datePosted")),
            requisition_id=((posting.get("job") or {}).get("requisition_id") or None),
        )


def _description_html(posting: dict[str, Any]) -> str:
    parts = []
    for key, header_key in SECTIONS:
        body = (posting.get(key) or "").strip()
        if not body or not html_to_text(body):
            continue
        heading = (posting.get(header_key) or "").strip() if header_key else ""
        parts.append(f"<h3>{html.escape(heading)}</h3>\n{body}" if heading else body)
    return "\n".join(parts)


def _location(loc: dict[str, Any]) -> str:
    """City (else the location's name) and province. The API gives no country."""
    place = (loc.get("city") or loc.get("name") or "").strip()
    province = (loc.get("province") or "").strip()
    if province and province.lower() != place.lower():
        place = f"{place}, {province}" if place else province
    return clean_location(place)


def _salary(posting: dict[str, Any]) -> Salary | None:
    if not posting.get("compensation_visible"):
        return None
    low, high = posting.get("compensation_minimum"), posting.get("compensation_maximum")
    text = (posting.get("compensation") or "").strip() or None
    if low is None and high is None:
        return Salary(raw=text) if text else None  # e.g. "Competitive"
    currency = (posting.get("compensation_currency") or "").upper() or None
    return Salary(
        min=Decimal(str(low)) if low is not None else None,
        max=Decimal(str(high)) if high is not None else None,
        currency=currency if currency and len(currency) == 3 else None,
        period=guess_period(posting.get("compensation_frequency") or ""),
        raw=text,
    )
