"""iCIMS career sites. See docs/connectors/icims.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import ClassVar
from urllib.parse import urlsplit

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.html_template import HtmlTemplateConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    html_to_text,
    jsonld,
    mentions_remote,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

_SUBDOMAIN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_JOB_ID = re.compile(r"/jobs/(\d+)/")
_PAGES = re.compile(r"Page \d+ of (\d+)")
MAX_PAGES = 200


def _base(site: str) -> str:
    return f"https://{site}.icims.com"


class ICIMSConnector(HtmlTemplateConnector):
    platform: ClassVar[str] = "icims"
    name: ClassVar[str] = "iCIMS"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # JSON-LD baseSalary, when given
        "employment_type": True,  # JSON-LD employmentType
        "remote": False,  # only when the location or JSON-LD says so
        "posted_at": True,  # JSON-LD datePosted
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description is on the job page

    def detect(self, url: str) -> SourceRef | None:
        """`{site}.icims.com`, where the site name varies: careers-x, uscareers-x, external-x."""
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(".icims.com") or host.count(".") != 2:
            return None
        site = host.split(".")[0]
        if site in {"www", "api", "developer", "community"} or not _SUBDOMAIN.match(site):
            return None
        return SourceRef(platform=self.platform, identifier=site, url=f"{_base(site)}/jobs")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Search pages (`pr=0..`) in the iframe view. The page count comes from the
        paging block ("Page 1 of 8"); every page but the last must be non-empty."""
        seen: set[str] = set()
        pages, page_no = 1, 0
        while page_no < min(pages, MAX_PAGES):
            url = f"{_base(source.identifier)}/jobs/search"
            try:
                response = await ctx.get(url, params={"ss": 1, "pr": page_no, "in_iframe": 1})
            except FetchError as exc:
                if exc.status == 404 and page_no == 0:
                    raise SourceNotFound(f"no iCIMS site '{source.identifier}'") from exc
                raise IncompleteRun(f"search page {page_no} failed: {exc}") from exc
            page = Selector(text=response.text)
            if page_no == 0:
                title = (page.xpath("string(//title)").get() or "").strip()
                if title == "Unavailable":
                    raise SourceNotFound(f"iCIMS site '{source.identifier}' is unavailable")
                counts = [int(n) for n in _PAGES.findall(response.text)]
                pages = max(counts) if counts else 1
            cards = page.css("li.iCIMS_JobCardItem")
            if not cards and page_no < pages - 1:
                raise IncompleteRun(f"search page {page_no} of {pages} had no jobs")
            for card in cards:
                href = card.css("a.iCIMS_Anchor::attr(href)").get() or ""
                match = _JOB_ID.search(href)
                if not match or match.group(1) in seen:
                    continue
                seen.add(match.group(1))
                place = [
                    " ".join(t.split())
                    for t in card.css(".header.left span:not(.sr-only)::text").getall()
                    if t.strip()
                ]
                yield RawJob(
                    source=source,
                    external_id=match.group(1),
                    data={
                        "title": " ".join(card.css(".title h3").xpath("string(.)").get("").split()),
                        "url": href.split("?")[0],
                        "location": place[0] if place else "",
                        "posted": card.css(".header.right span::attr(title)").get(),
                    },
                )
            page_no += 1

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        url = raw.data.get("url") or f"{_base(raw.source.identifier)}/jobs/{raw.external_id}/job"
        response = await ctx.get(url, params={"in_iframe": 1})
        found = jsonld.job_postings(response.text)
        raw.detail = found[0] if found else {}
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        page = raw.detail or {}
        description_html = str(page.get("description") or "")
        places = [*jsonld.locations(page), *_card_places(job.get("location"))]
        locations = unique_locations(p for p in places if _real_place(p))
        url = str(page.get("url") or job.get("url") or "")
        remote = jsonld.remote_status(page)
        if remote is None and mentions_remote(*locations):
            remote = RemoteStatus.REMOTE
        return JobRecord(
            external_id=raw.external_id,
            title=(page.get("title") or job.get("title") or "").strip(),
            company=jsonld.company_name(page) or raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=clean_location(locations[0]) if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),  # applications start on the job page
            salary=jsonld.salary(page),
            employment_type=jsonld.job_employment_type(page),
            remote=remote,
            posted_at=jsonld.parse_date(page.get("datePosted")) or _card_date(job.get("posted")),
        )


def _card_places(value: str | None) -> list[str]:
    """'US-GA-Lawrenceville' → 'Lawrenceville, GA, US'; several are joined with " | "."""
    places = []
    for part in (value or "").split("|"):
        part = part.strip()
        bits = part.split("-", 2)
        if len(bits) == 3 and len(bits[0]) == 2 and bits[0].isupper():
            part = f"{bits[2]}, {bits[1]}, {bits[0]}"
        if part:
            places.append(part)
    return places


def _real_place(place: str) -> bool:
    """iCIMS fills empty address fields with "UNAVAILABLE"."""
    return bool(place) and "UNAVAILABLE" not in place.upper()


def _card_date(value: str | None) -> datetime | None:
    """'11/10/2026 5:03 PM' (the site's own time zone; read as UTC)."""
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%m/%d/%Y %I:%M %p").replace(tzinfo=UTC)
    except ValueError:
        return None
