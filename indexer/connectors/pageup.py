"""PageUp career sites (careers.pageuppeople.com). See docs/connectors/pageup.md."""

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
from indexer.normalise import (
    canonical_url,
    clean_location,
    employment_type,
    html_to_text,
    mentions_remote,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

SITE = "https://careers.pageuppeople.com"
NS = {"job": "http://pageuppeople.com/"}
_TENANT = re.compile(r"^(\d+)/([a-z0-9-]+)/([a-z]{2}(?:-[a-z]{2})?)$")
# Values are joined with "," and levels with "|"; a comma followed by a space is part of
# a value ("Head Office, Canberra").
_VALUE_SPLIT = re.compile(r",(?=\S)")


class PageUpConnector(PublicFeedConnector):
    platform: ClassVar[str] = "pageup"
    name: ClassVar[str] = "PageUp"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,  # only inside the description text
        "employment_type": True,  # job:workType
        "remote": False,  # only when the location says so
        "posted_at": True,  # pubDate
        "requisition_id": True,  # job:refNo
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = False  # the feed carries the description; job pages sit behind a challenge

    def detect(self, url: str) -> SourceRef | None:
        """`careers.pageuppeople.com/{client}/{channel}/{locale}`; identifier those three."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        if parts.netloc.lower() != "careers.pageuppeople.com":
            return None
        segments = [s.lower() for s in parts.path.split("/") if s][:3]
        tenant = "/".join(segments)
        if not _TENANT.match(tenant):
            return None
        return SourceRef(platform=self.platform, identifier=tenant, url=f"{SITE}/{tenant}")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The tenant's RSS feed lists every open job with its description. (The HTML
        listing agrees where it can be read; some tenants hide it behind a challenge.)"""
        try:
            response = await ctx.get(f"{SITE}/{source.identifier}/latest_jobs.rss")
        except FetchError as exc:
            if exc.status == 404:
                raise SourceNotFound(f"no PageUp site '{source.identifier}'") from exc
            raise IncompleteRun(f"feed failed: {exc}") from exc
        feed = Selector(text=response.text, type="xml")
        for prefix, uri in NS.items():
            feed.register_namespace(prefix, uri)
        if not feed.xpath("/rss/channel"):
            raise IncompleteRun("response is not an RSS feed")
        for item in feed.xpath("/rss/channel/item"):
            link = item.xpath("normalize-space(link)").get() or ""
            job_id = (
                item.xpath("normalize-space(job:refNo)").get() or link.rstrip("/").split("/")[-1]
            )
            if not job_id:
                raise IncompleteRun("item without a job number")
            data = {
                "title": item.xpath("normalize-space(title)").get() or "",
                "link": link,
                "description_html": (item.xpath("string(job:description)").get() or "").strip(),
                "pub_date": item.xpath("normalize-space(pubDate)").get() or "",
                "apply": item.xpath("normalize-space(job:applyLink)").get() or "",
                "closing": item.xpath("normalize-space(job:closingDate)").get() or "",
                "location": item.xpath("normalize-space(job:location)").get() or "",
                "work_type": item.xpath("normalize-space(job:workType)").get() or "",
            }
            yield RawJob(source=source, external_id=job_id, data=data)

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        locations = unique_locations(_places(job.get("location") or ""))
        remote = RemoteStatus.REMOTE if mentions_remote(*locations) else None
        link = job.get("link") or f"{SITE}/{raw.source.identifier}/job/{raw.external_id}"
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("title") or "").strip(),
            # The feed has no company name; it comes from the source row.
            company=raw.source.company_name or raw.source.identifier,
            description_html=job.get("description_html") or "",
            description_text=html_to_text(job.get("description_html") or ""),
            location=clean_location(locations[0]) if locations else "",
            locations=locations,
            source_url=link,
            apply_url=canonical_url(job.get("apply") or link),
            employment_type=employment_type(job.get("work_type")),
            remote=remote,
            posted_at=_rfc822(job.get("pub_date")),
            requisition_id=raw.external_id,
        )


def _places(value: str) -> list[str]:
    """'England|Newcastle Upon Tyne' → 'Newcastle Upon Tyne, England'. A first level that is
    a label rather than a place ("Work Location/s (Visible)|Adelaide CBD") is dropped."""
    places = []
    for entry in _VALUE_SPLIT.split(value):
        levels = [lv.strip() for lv in entry.split("|") if lv.strip()]
        if not levels:
            continue
        if len(levels) > 1 and ("(" in levels[0] or "location" in levels[0].lower()):
            levels = levels[1:]
        places.append(", ".join(reversed(levels)))
    return places


def _rfc822(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return parsedate_to_datetime(value.replace(" Z", " +0000"))
    except (TypeError, ValueError):
        return None
