"""Teamtailor career sites. See docs/connectors/teamtailor.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import ClassVar
from urllib.parse import urlsplit

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import canonical_url, clean_location, html_to_text, unique_locations
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

_SUBDOMAIN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
# remoteStatus values seen: none, onsite, hybrid, temporary; `fully` per Teamtailor's
# settings. "none" means not stated (on site has its own value).
_REMOTE = {
    "fully": RemoteStatus.REMOTE,
    "remote": RemoteStatus.REMOTE,
    "hybrid": RemoteStatus.HYBRID,
    "onsite": RemoteStatus.ONSITE,
}
_JOB_ID = re.compile(r"/jobs/(\d+)")


def _base(company: str) -> str:
    return f"https://{company}.teamtailor.com"


class TeamtailorConnector(PublicFeedConnector):
    platform: ClassVar[str] = "teamtailor"
    name: ClassVar[str] = "Teamtailor"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,
        "employment_type": False,
        "remote": True,  # remoteStatus
        "posted_at": True,  # pubDate
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = False

    def detect(self, url: str) -> SourceRef | None:
        """`{company}.teamtailor.com`. Custom career domains are not recognised."""
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(".teamtailor.com") or host.count(".") != 2:
            return None
        company = host.split(".")[0]
        if company in {"www", "app", "api", "career", "support"} or not _SUBDOMAIN.match(company):
            return None
        return SourceRef(platform=self.platform, identifier=company, url=_base(company))

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The RSS feed lists every published job with its description. No paging."""
        try:
            response = await ctx.get(f"{_base(source.identifier)}/jobs.rss")
        except FetchError as exc:
            if exc.status == 404:
                raise SourceNotFound(f"no Teamtailor site '{source.identifier}'") from exc
            raise IncompleteRun(f"RSS request failed: {exc}") from exc
        feed = Selector(text=response.text, type="xml")
        feed.remove_namespaces()
        if not feed.xpath("/rss/channel"):
            raise IncompleteRun("response is not an RSS feed")
        channel_title = feed.xpath("normalize-space(/rss/channel/title)").get() or ""
        for item in feed.xpath("/rss/channel/item"):
            link = item.xpath("normalize-space(link)").get() or ""
            guid = item.xpath("normalize-space(guid)").get() or ""
            if not guid:
                raise IncompleteRun("item without guid")
            places = []
            for loc in item.xpath("locations/location"):
                city = loc.xpath("normalize-space(city)").get()
                country = loc.xpath("normalize-space(country)").get()
                name = loc.xpath("normalize-space(name)").get()
                places.append(", ".join(p for p in (city, country) if p) or name or "")
            data = {
                "title": item.xpath("normalize-space(title)").get() or "",
                "description_html": (item.xpath("string(description)").get() or "").strip(),
                "pub_date": item.xpath("normalize-space(pubDate)").get() or "",
                "link": link,
                "remote_status": (item.xpath("normalize-space(remoteStatus)").get() or "").lower(),
                "locations": places,
                "department": item.xpath("normalize-space(department)").get() or "",
                "company": item.xpath("normalize-space(company_name)").get() or channel_title,
            }
            yield RawJob(source=source, external_id=guid, data=data)

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        locations = unique_locations(job.get("locations") or [])
        remote = _REMOTE.get(job.get("remote_status") or "")
        if not locations and remote is RemoteStatus.REMOTE:
            locations = ["Remote"]
        link = job.get("link") or ""
        return JobRecord(
            external_id=raw.external_id,
            title=job.get("title") or "",
            company=job.get("company") or raw.source.company_name or raw.source.identifier,
            description_html=job.get("description_html") or "",
            description_text=html_to_text(job.get("description_html") or ""),
            location=clean_location(locations[0]) if locations else "",
            locations=locations,
            source_url=link,
            apply_url=canonical_url(f"{link.rstrip('/')}/applications/new") if link else "",
            remote=remote,
            posted_at=_parse_date(job.get("pub_date")),
            requisition_id=None,
        )


def _parse_date(value: str | None) -> datetime | None:
    """RFC 822: 'Thu, 05 Nov 2026 12:04:34 +0000'."""
    if not value:
        return None
    try:
        return parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
