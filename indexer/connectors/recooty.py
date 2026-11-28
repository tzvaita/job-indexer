"""Recooty career pages (jobs.recooty.com/{company}). See docs/connectors/recooty.md.

Checked live on 2026-11-28 (Davis Cartage, Gibbons Group and others from the site's
sitemap): a company's page lists 10 jobs a page (`?page=N`, with links to the next
pages), job pages are `/{company}/{title-slug}-{id}` with `JobPosting` JSON-LD. Unknown
companies and removed jobs answer 404. `jobs.recooty.com/sitemap.xml` lists every job,
which is where the seed list came from; the site-wide XML feed (`/jobfeed/feed.php`) only
carries some of them (225 of about 1,400), so it isn't used.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import ClassVar
from urllib.parse import urlsplit

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.jsonld import GONE_STATUSES, ListPageJsonLdConnector
from indexer.transport import FetchContext, FetchError

HOST = "jobs.recooty.com"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_NOT_COMPANIES = {"search", "jobfeed", "sitemap.xml", "robots.txt", "category"}
MAX_PAGES = 200


class RecootyConnector(ListPageJsonLdConnector):
    platform: ClassVar[str] = "recooty"
    name: ClassVar[str] = "Recooty"
    # jobs.recooty.com/davis-cartage-company/local-class-a-driver-niles-mi-da648
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/[a-z0-9-]+/(?P<slug>[^/]+?)/?$")
    _ID = re.compile(r"-(?P<id>[a-z]{1,3}\d+)$")
    # One request a second drew a Cloudflare challenge after 8 pages; every 2 s passed.
    transport = Transport(client="http", rate_per_host=0.5)

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        segments = [s for s in parts.path.split("/") if s]
        if parts.netloc.lower() != HOST or not segments:
            return None
        company = segments[0].lower()
        if company in _NOT_COMPANIES or not _SLUG.match(company):
            return None
        return SourceRef(platform=self.platform, identifier=company, url=self._home(company))

    def job_id(self, url: str) -> str | None:
        """The short id at the end of the job's slug (`da648`), else the whole slug."""
        found = self.job_path.search(urlsplit(url).path)
        if not found:
            return None
        slug = found.group("slug")
        short = self._ID.search(slug)
        return short.group("id") if short else slug

    def list_url(self, source: SourceRef) -> str:
        if not _SLUG.match(source.identifier):
            raise IncompleteRun(f"'{source.identifier}' is not a Recooty company slug")
        return self._home(source.identifier)

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Every page of the company's list, until a page links no next one."""
        home = self.list_url(source)
        prefix = f"/{source.identifier}/"
        seen: set[str] = set()
        page = 1
        while True:
            url = home if page == 1 else f"{home}?page={page}"
            try:
                response = await ctx.get(url)
            except FetchError as exc:
                if page == 1 and exc.status in GONE_STATUSES:
                    raise SourceNotFound(f"no Recooty page '{source.identifier}'") from exc
                raise IncompleteRun(f"page {page} failed: {exc}") from exc
            doc = Selector(text=response.text)
            for href in doc.xpath("//a/@href").getall():
                parts = urlsplit(href)
                if parts.netloc not in ("", HOST) or not parts.path.startswith(prefix):
                    continue
                job_id = self.job_id(parts.path)
                if job_id and job_id not in seen:
                    seen.add(job_id)
                    link = f"https://{HOST}{parts.path}"
                    yield RawJob(
                        source=source, external_id=job_id, data={"url": link, "lastmod": ""}
                    )
            pages = {int(n) for n in re.findall(r"[?&]page=(\d+)", response.text)}
            if page + 1 not in pages:
                break
            page += 1
            if page > MAX_PAGES:
                raise IncompleteRun(f"more than {MAX_PAGES} pages")

    @staticmethod
    def _home(company: str) -> str:
        return f"https://{HOST}/{company}"
