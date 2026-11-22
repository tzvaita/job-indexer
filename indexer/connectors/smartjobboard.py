"""SmartJobBoard job boards (paged list + JSON-LD). See docs/connectors/smartjobboard.md."""

from __future__ import annotations

import math
import re
from collections.abc import AsyncIterator
from typing import ClassVar
from urllib.parse import urljoin

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef
from indexer.connectors.families.jsonld import JsonLdBoardConnector
from indexer.transport import FetchContext, FetchError

_FOUND = re.compile(r"([\d,]+)\s+jobs?\s+found", re.I)
PAGE_SIZE = 20  # the list's own step
MAX_PAGES = 1000


class SmartJobBoardConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "smartjobboard"
    name: ClassVar[str] = "SmartJobBoard"
    # jobs.psychologicalscience.org/job/14060/assistant-professor/
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/job/(?P<id>\d+)(/[^/]*)?/?$")
    hosted_suffixes: ClassVar[tuple[str, ...]] = (".mysmartjobboard.com",)

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The sitemap lists category and city pages, not jobs. The job list says how many
        there are ("68 jobs found") and `?p=N` returns the first N pages at once (its "load
        more" button), so one request reads the whole list, checked against that count."""
        origin = self._origin(source)
        first = await self._page(f"{origin}/jobs/", ctx, first=True)
        found = _FOUND.search(" ".join(first.xpath("//text()").getall()))
        if not found:
            raise IncompleteRun("job list without its count")
        total = int(found.group(1).replace(",", ""))
        pages = math.ceil(total / PAGE_SIZE)
        urls = self._links(first, origin)
        if pages > 1:
            urls.update(self._links(await self._page(f"{origin}/jobs/?p={pages}", ctx), origin))
        if len(urls) < total and pages <= MAX_PAGES:
            # Large boards cap the "load more" list (ApartmentJobs: 20 of 15,546); their
            # pages are read one by one instead.
            for number in range(2, pages + 1):
                urls.update(
                    self._links(await self._page(f"{origin}/jobs/?page={number}", ctx), origin)
                )
        if len(urls) < total:
            raise IncompleteRun(f"found {len(urls)} of {total} jobs")
        for job_id, url in urls.items():
            yield RawJob(source=source, external_id=job_id, data={"url": url})

    def _links(self, page: Selector, origin: str) -> dict[str, str]:
        urls: dict[str, str] = {}
        for href in page.xpath("//a/@href").getall():
            url = urljoin(f"{origin}/", href)
            job_id = self.job_id(url) if url.startswith(origin) else None
            if job_id:
                urls.setdefault(job_id, url.split("?")[0])
        return urls

    async def _page(self, url: str, ctx: FetchContext, *, first: bool = False) -> Selector:
        try:
            response = await ctx.get(url)
        except FetchError as exc:
            if first and exc.status in (404, 410):
                raise SourceNotFound(f"no SmartJobBoard list at {url}") from exc
            raise IncompleteRun(f"{url} failed: {exc}") from exc
        return Selector(text=response.text)
