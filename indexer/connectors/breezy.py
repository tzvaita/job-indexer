"""Breezy HR career sites. See docs/connectors/breezy.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any, ClassVar
from urllib.parse import urlsplit

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import (
    canonical_url,
    employment_type,
    html_to_text,
    jsonld,
    parse_salary_text,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

_SUBDOMAIN = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _base(company: str) -> str:
    return f"https://{company}.breezy.hr"


class BreezyConnector(PublicFeedConnector):
    platform: ClassVar[str] = "breezy"
    name: ClassVar[str] = "Breezy HR"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # free text, parsed
        "employment_type": True,  # type.id
        "remote": True,  # location.is_remote (true only)
        "posted_at": True,  # published_date
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = True  # the description is only on the job page

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(".breezy.hr") or host.count(".") != 2:
            return None
        company = host.split(".")[0]
        if company in {"www", "app", "api", "help"} or not _SUBDOMAIN.match(company):
            return None
        return SourceRef(platform=self.platform, identifier=company, url=_base(company))

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """`/json` lists every published position (no description). No paging, no total."""
        try:
            positions = await ctx.get_json(f"{_base(source.identifier)}/json")
        except FetchError as exc:
            if exc.status == 404:
                raise SourceNotFound(f"no Breezy site '{source.identifier}'") from exc
            raise IncompleteRun(f"position list failed: {exc}") from exc
        if not isinstance(positions, list):
            raise IncompleteRun("unexpected response shape: not a list")
        for position in positions:
            position_id = str(position.get("id") or "")
            if not position_id:
                raise IncompleteRun("position without id")
            yield RawJob(source=source, external_id=position_id, data=position)

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        """The description: the job page's JSON-LD, else its description block."""
        url = raw.data.get("url") or f"{_base(raw.source.identifier)}/p/{raw.external_id}"
        response = await ctx.get(url)
        found = jsonld.job_postings(response.text)
        description = str((found[0] if found else {}).get("description") or "")
        if not description.strip():  # some pages have no JSON-LD: read the page itself
            block = Selector(text=response.text).css("div.position-description div.description")
            description = "".join(block.xpath("./node()").getall()).strip()
        raw.detail = {"description": description}
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        position = raw.data
        description_html = str((raw.detail or {}).get("description") or "")
        primary = position.get("location") or {}
        places = [_place(loc) for loc in [primary, *(position.get("locations") or [])]]
        locations = unique_locations(places)
        url = position.get("url") or f"{_base(raw.source.identifier)}/p/{raw.external_id}"
        country = ((primary.get("country") or {}).get("id") or "").upper()
        company = (position.get("company") or {}).get("name")
        return JobRecord(
            external_id=raw.external_id,
            title=position.get("name") or "",
            company=company or raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(f"{url.rstrip('/')}/apply"),
            salary=parse_salary_text(
                position.get("salary"), dollar_currency="USD" if country == "US" else None
            ),
            employment_type=employment_type(
                (position.get("type") or {}).get("id") or (position.get("type") or {}).get("name")
            ),
            remote=RemoteStatus.REMOTE if primary.get("is_remote") is True else None,
            posted_at=jsonld.parse_date(position.get("published_date")),
        )


def _place(loc: dict[str, Any]) -> str:
    """'City, State, Country' from a Breezy location."""
    if not loc:
        return ""
    state = (loc.get("state") or {}).get("name")
    country = (loc.get("country") or {}).get("name")
    parts = [p for p in (loc.get("city"), state, country) if p]
    return ", ".join(parts) or (loc.get("name") or "")
