"""Job boards read from their sitemap plus `JobPosting` JSON-LD on each listing.

Most job board platforms (Group D) publish every open listing in a sitemap and mark each
listing page up for Google Jobs. One generic reader covers them; each platform says which
URLs are job pages and how to recognise its boards. See docs/connectors/jsonld-boards.md.
"""

from __future__ import annotations

import gzip
import html
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, ClassVar
from urllib.parse import urlsplit

from parsel import Selector

from indexer.connectors.base import (
    Connector,
    IncompleteRun,
    RawJob,
    SourceNotFound,
    SourceRef,
    Transport,
)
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

_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
_SITEMAP_LINE = re.compile(r"(?im)^\s*sitemap:\s*(\S+)")
MAX_SITEMAPS = 200
GONE_STATUSES = frozenset({404, 410})


class JsonLdBoardConnector(Connector):
    """A board on one host. Subclasses set `platform`, `name` and `job_path` (a regex on
    the URL path that matches job pages; its `id` group, if any, is the job's id)."""

    family: ClassVar[str] = "jsonld"
    kind = "board"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # baseSalary, when the employer gives one
        "employment_type": True,  # employmentType
        "remote": True,  # jobLocationType TELECOMMUTE
        "posted_at": True,  # datePosted
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the listing pages hold the JobPosting
    job_path: ClassVar[re.Pattern[str]]
    # Sitemaps in an index worth reading: those whose URL matches, when any does.
    job_sitemap: ClassVar[re.Pattern[str]] = re.compile(r"job|vacanc|position|career", re.I)
    # Sitemaps never worth reading (search-result pages, say), roots and children alike.
    skip_sitemap: ClassVar[re.Pattern[str] | None] = None
    # Hosts the platform serves boards on, for `detect` (custom domains are added by host).
    hosted_suffixes: ClassVar[tuple[str, ...]] = ()

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not any(host.endswith(suffix) for suffix in self.hosted_suffixes):
            return None
        return SourceRef(platform=self.platform, identifier=host, url=f"https://{host}/")

    def _origin(self, source: SourceRef) -> str:
        host = source.identifier.lower().strip("/")
        if not _HOST.match(host):
            raise IncompleteRun(f"'{source.identifier}' is not a host name")
        return f"https://{host}"

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Every job URL in the board's sitemaps (named in robots.txt, else /sitemap.xml),
        following sitemap indexes. A sitemap that can't be read fails the run."""
        origin = self._origin(source)
        roots = [u for u in await self._roots(origin, ctx) if not self._skipped(u)]
        seen: set[str] = set()
        queue, read = list(roots), 0
        while queue:
            if read >= MAX_SITEMAPS:
                raise IncompleteRun(f"more than {MAX_SITEMAPS} sitemaps")
            url = queue.pop(0)
            read += 1
            urls, children = await self._sitemap(url, ctx, first=read == 1)
            children = [c for c in children if not self._skipped(c)]
            if children:
                # Match the path only: a board's host often says "jobs" itself.
                wanted = [c for c in children if self.job_sitemap.search(urlsplit(c).path)]
                queue.extend(wanted or children)
            for loc, lastmod in urls:
                job_id = self.job_id(loc)
                if job_id and job_id not in seen:
                    seen.add(job_id)
                    yield RawJob(
                        source=source, external_id=job_id, data={"url": loc, "lastmod": lastmod}
                    )

    def _skipped(self, url: str) -> bool:
        return bool(self.skip_sitemap and self.skip_sitemap.search(urlsplit(url).path))

    def job_id(self, url: str) -> str | None:
        """The job's id from its URL, or None if it isn't a job page."""
        parts = urlsplit(url)
        found = self.job_path.search(parts.path)
        if not found:
            return None
        if "id" in found.groupdict() and found.group("id"):
            return found.group("id")
        return parts.path.strip("/")

    async def _roots(self, origin: str, ctx: FetchContext) -> list[str]:
        try:
            robots = await ctx.get(f"{origin}/robots.txt", allow=GONE_STATUSES)
        except FetchError as exc:
            raise IncompleteRun(f"robots.txt failed: {exc}") from exc
        named = _SITEMAP_LINE.findall(robots.text) if robots.status_code == 200 else []
        same_host = [u for u in named if urlsplit(u).netloc.lower() == urlsplit(origin).netloc]
        return same_host or named or [f"{origin}/sitemap.xml"]

    async def _sitemap(
        self, url: str, ctx: FetchContext, *, first: bool
    ) -> tuple[list[tuple[str, str]], list[str]]:
        try:
            response = await ctx.get(url)
        except FetchError as exc:
            if first and exc.status in GONE_STATUSES:
                raise SourceNotFound(f"no sitemap at {url}") from exc
            raise IncompleteRun(f"sitemap {url} failed: {exc}") from exc
        body = response.content
        if body[:2] == b"\x1f\x8b":
            body = gzip.decompress(body)
        doc = Selector(text=body.decode("utf-8", errors="replace"), type="xml")
        doc.remove_namespaces()
        if not doc.xpath("/urlset | /sitemapindex"):
            raise IncompleteRun(f"{url} is not a sitemap")
        urls = [
            (
                (u.xpath("normalize-space(loc)").get() or "").strip(),
                (u.xpath("normalize-space(lastmod)").get() or "").strip(),
            )
            for u in doc.xpath("/urlset/url")
        ]
        children = [c.strip() for c in doc.xpath("/sitemapindex/sitemap/loc/text()").getall()]
        return [(loc, mod) for loc, mod in urls if loc], children

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        response = await ctx.get(raw.data["url"], allow=GONE_STATUSES)
        found = jsonld.job_postings(response.text) if response.status_code == 200 else []
        raw.detail = {
            "status": response.status_code,
            "posting": dict(found[0]) if found else None,
            "final_url": str(response.url),
        }
        return raw

    def is_gone(self, raw: RawJob) -> bool:
        """Rule 4: a 404 or 410, a page without its JobPosting, or validThrough past."""
        detail = raw.detail
        if detail is None:
            return False  # not fetched (a failed request): no evidence either way
        if detail.get("status") in GONE_STATUSES or not detail.get("posting"):
            return True
        until = jsonld.parse_date(detail["posting"].get("validThrough"))
        return until is not None and until < _now()

    def normalise(self, raw: RawJob) -> JobRecord:
        detail = raw.detail or {}
        posting: dict[str, Any] = detail.get("posting") or {}
        description_html = _unescaped(str(posting.get("description") or ""))
        locations = unique_locations(clean_location(p) for p in jsonld.locations(posting) if p)
        remote = jsonld.remote_status(posting)
        if remote is None and mentions_remote(*locations):
            remote = RemoteStatus.REMOTE
        if not locations and remote == RemoteStatus.REMOTE:
            locations = ["Remote"]
        url = canonical_url(str(raw.data.get("url") or ""))
        return JobRecord(
            external_id=raw.external_id,
            title=html_to_text(str(posting.get("title") or "")).strip(),
            company=jsonld.company_name(posting) or raw.source.company_name or "",
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=self.apply_url(raw, posting) or url,
            salary=jsonld.salary(posting),
            employment_type=jsonld.job_employment_type(posting),
            remote=remote,
            posted_at=jsonld.parse_date(posting.get("datePosted")),
            requisition_id=_identifier(posting),
        )

    def apply_url(self, raw: RawJob, posting: dict[str, Any]) -> str | None:
        """The listing page, unless a platform knows where its apply links live."""
        return None


def _unescaped(description: str) -> str:
    """Some boards escape the description's HTML a second time ("&lt;p&gt;…"): undo that
    when the text has escaped tags and no real ones."""
    if "<" not in description and re.search(r"&lt;/?[a-zA-Z]", description):
        return html.unescape(description)
    return description


def _now() -> datetime:
    return datetime.now(UTC)


def _identifier(posting: dict[str, Any]) -> str | None:
    value = posting.get("identifier")
    if isinstance(value, dict):
        value = value.get("value")
    text = str(value or "").strip()
    return text or None


class ListPageJsonLdConnector(JsonLdBoardConnector):
    """A careers page that links every open job, each job page carrying `JobPosting`
    JSON-LD (Kula, FirstStage). Subclasses give `list_url` and `job_path`."""

    kind = "ats"

    def list_url(self, source: SourceRef) -> str:
        raise NotImplementedError

    def check_list_page(self, source: SourceRef, html: str) -> None:
        """Raise `SourceNotFound` for a "not found" page served with HTTP 200."""

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        url = self.list_url(source)
        try:
            response = await ctx.get(url)
        except FetchError as exc:
            if exc.status in GONE_STATUSES:
                raise SourceNotFound(f"no careers page at {url}") from exc
            raise IncompleteRun(f"careers page failed: {exc}") from exc
        self.check_list_page(source, response.text)
        origin = f"{urlsplit(str(response.url)).scheme}://{urlsplit(str(response.url)).netloc}"
        seen: set[str] = set()
        hrefs = Selector(text=response.text).xpath("//a/@href").getall()
        hrefs += jsonld.item_list_urls(response.text)
        for href in hrefs:
            link = href if href.startswith("http") else f"{origin}/{href.lstrip('/')}"
            job_id = (
                self.job_id(link.split("?")[0])
                if urlsplit(link).netloc == urlsplit(origin).netloc
                else None
            )
            if job_id and job_id not in seen:
                seen.add(job_id)
                yield RawJob(
                    source=source,
                    external_id=job_id,
                    data={"url": link.split("?")[0], "lastmod": ""},
                )
