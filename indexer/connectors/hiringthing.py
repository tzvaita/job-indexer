"""HiringThing career sites ({company}.hiringthing.com). See docs/connectors/hiringthing.md.

Checked live on 2026-11-28 (Demco, SWBC PEO, VisionSpark and others): `/api/rss.xml`
lists every open job (`/job/{id}/{slug}`, the same jobs as the site's home page) with its
place and full description, and each job page has `JobPosting` JSON-LD (place, posting
date). HiringThing is white-label: partners' sites on their own domains run the same
software, and are added by host.

An unknown subdomain answers a Cloudflare challenge (a blocked run), a removed job 404.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import ClassVar

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef
from indexer.connectors.families.jsonld import GONE_STATUSES, JsonLdBoardConnector
from indexer.normalise import clean_location
from indexer.records import JobRecord
from indexer.transport import FetchContext, FetchError


class HiringThingConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "hiringthing"
    name: ClassVar[str] = "HiringThing"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,
        "employment_type": False,
        "remote": False,
        "posted_at": True,  # datePosted
        "requisition_id": False,
    }
    # demco.hiringthing.com/job/1076953/senior-designer
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/job/(?P<id>\d+)(/[^/]*)?/?$")
    hosted_suffixes: ClassVar[tuple[str, ...]] = (".hiringthing.com",)

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The site's RSS feed: one item per open job, no paging."""
        url = f"{self._origin(source)}/api/rss.xml"
        try:
            response = await ctx.get(url)
        except FetchError as exc:
            if exc.status in GONE_STATUSES:
                raise SourceNotFound(f"no HiringThing feed at {url}") from exc
            raise IncompleteRun(f"job feed failed: {exc}") from exc
        feed = Selector(body=response.content, type="xml")
        feed.remove_namespaces()
        if not feed.xpath("/rss/channel"):
            raise IncompleteRun("job feed is not RSS")
        seen: set[str] = set()
        for item in feed.xpath("/rss/channel/item"):
            link = item.xpath("normalize-space(link)").get() or ""
            job_id = self.job_id(link)
            if not job_id:
                raise IncompleteRun(f"feed item without a job link: {link!r}")
            if job_id in seen:
                continue
            seen.add(job_id)
            data = {
                "url": link,
                "lastmod": "",
                "title": item.xpath("normalize-space(title)").get() or "",
                "location": item.xpath("normalize-space(location)").get() or "",
            }
            yield RawJob(source=source, external_id=job_id, data=data)

    def normalise(self, raw: RawJob) -> JobRecord:
        """The job page's JSON-LD; the feed's place when the page gives none."""
        record = super().normalise(raw)
        place = clean_location(raw.data.get("location") or "")
        if not record.location and place:
            record = record.model_copy(update={"location": place, "locations": [place]})
        return record
