"""ejobsitesoftware.com job boards (self-hosted PHP, each on its own domain). See
docs/connectors/ejobsitesoftware.md.

Checked live on 2026-11-28 (Eyetastic Jobs, JobQlick, ConnectAgri and others from the
vendor's client page):

- `/rss/job.php` lists every open job with title, company, place, salary and the full
  description. Two layouts are in use: `job:companyName` (namespaced, camel case) and
  `companyname` (plain, lower case, the job URL in `<links>`).
- The search page (`POST /job_search.php`, `action=search`) shows "Page : 1 of N" at
  10 a page. The feed's size is checked against it, so a cut-short feed fails the run.
- Each job page (`/{id}/{slug}.html`) has `JobPosting` JSON-LD, but without a place and
  with the description escaped twice. It is read (for new and changed jobs only) for the
  posting date, employment type and `validThrough`.

The boards' sitemaps list the vendor's demo install, not their own jobs, so the JSON-LD
family's sitemap walk isn't used.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any, ClassVar
from urllib.parse import urlsplit

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef
from indexer.connectors.families import jsonld as family
from indexer.connectors.families.jsonld import GONE_STATUSES, JsonLdBoardConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    html_to_text,
    jsonld,
    mentions_remote,
    parse_salary_text,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

_PAGES = re.compile(r"Page\s*:\s*\d+\s+of\s+(\d+)", re.I)
_RESULT = re.compile(r'class="job_search_title"')
# Fields kept from a feed item (lower-cased local names). The poster's contact email is
# in the feed too and deliberately left out.
_FIELDS = (
    "title",
    "companyname",
    "description",
    "shortdescription",
    "location",
    "state",
    "country",
    "salary",
    "link",
    "links",
)
_NO_VALUE = {"", "-", "0", "na", "n/a", "none"}


class EjobsiteSoftwareConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "ejobsitesoftware"
    name: ClassVar[str] = "ejobsitesoftware.com"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,  # a free-text salary, when the poster gives one
        "employment_type": True,  # employmentType on the job page
        "remote": False,
        "posted_at": True,  # datePosted on the job page
        "requisition_id": False,
    }
    # https://www.eyetasticjobs.com/824/Optical-Manager-Arlington-VA.html (the feed
    # sometimes drops the ".html").
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/(?P<id>\d+)/[^/]+$")

    def detect(self, url: str) -> SourceRef | None:
        """Boards are on their own domains: added by host (`indexer add`)."""
        return None

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        origin = await self._board_origin(source, ctx)
        try:
            response = await ctx.get(f"{origin}/rss/job.php")
        except FetchError as exc:
            if exc.status in GONE_STATUSES:
                raise SourceNotFound(f"no job feed on {source.identifier}") from exc
            raise IncompleteRun(f"job feed failed: {exc}") from exc
        feed = Selector(body=response.content, type="xml")
        feed.remove_namespaces()
        channel = feed.xpath("/rss/channel")
        if not channel:
            raise IncompleteRun("job feed is not RSS")
        site = channel.xpath("normalize-space(title)").get() or ""
        site = re.sub(r"\s*Job listings\s*$", "", site, flags=re.I)

        jobs: dict[str, dict[str, Any]] = {}
        for item in channel.xpath("item"):
            data: dict[str, Any] = {}
            for child in item.xpath("*"):
                key = child.xpath("local-name()").get().lower()
                if key in _FIELDS:
                    data[key] = (child.xpath("string()").get() or "").strip()
            link = data.pop("links", "") or data.pop("link", "")
            data.pop("link", None)
            job_id = self.job_id(link)
            if not job_id:
                raise IncompleteRun(f"feed item without a job link: {link!r}")
            jobs.setdefault(job_id, {**data, "url": _job_url(link), "site": site})

        await self._check_total(origin, len(jobs), ctx)
        for job_id, data in jobs.items():
            yield RawJob(source=source, external_id=job_id, data=data)

    async def _board_origin(self, source: SourceRef, ctx: FetchContext) -> str:
        """`https://{host}`, or `http://` for the boards without a certificate for it."""
        origin = self._origin(source)
        if source.url and source.url.startswith("http://"):
            return origin.replace("https://", "http://", 1)
        return origin

    async def _check_total(self, origin: str, found: int, ctx: FetchContext) -> None:
        """The search page's page count bounds the number of open jobs."""
        try:
            response = await ctx.post_form(f"{origin}/job_search.php", {"action": "search"})
        except FetchError as exc:
            raise IncompleteRun(f"search page failed: {exc}") from exc
        pages = _PAGES.search(response.text)
        shown = len(_RESULT.findall(response.text))
        if not pages:
            if shown == 0 and found == 0:
                return  # no jobs and no pager
            if found >= shown:
                return  # one page, no pager shown
            raise IncompleteRun(f"feed has {found} jobs, the search page shows {shown}")
        total_pages = int(pages.group(1))
        per_page = 10
        low, high = (total_pages - 1) * per_page + 1, total_pages * per_page
        if not low <= found <= high + per_page:
            raise IncompleteRun(
                f"feed has {found} jobs, the search shows {total_pages} pages ({low}-{high})"
            )

    def is_gone(self, raw: RawJob) -> bool:
        """A 404 or 410, a redirect to the board's error page (what a removed job gets,
        with HTTP 200), or `validThrough` past."""
        detail = raw.detail
        if detail is None:
            return False
        if detail.get("status") in GONE_STATUSES:
            return True
        if urlsplit(str(detail.get("final_url") or "")).path.endswith("/error.php"):
            return True
        posting = detail.get("posting") or {}
        until = jsonld.parse_date(str(posting.get("validThrough") or "").strip())
        return until is not None and until < family._now()  # noqa: SLF001

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        posting: dict[str, Any] = (raw.detail or {}).get("posting") or {}
        description_html = job.get("description") or job.get("shortdescription") or ""
        place = ", ".join(
            v for v in (_value(job.get(k)) for k in ("location", "state", "country")) if v
        )
        location = clean_location(place) or ""
        remote = RemoteStatus.REMOTE if mentions_remote(location, job.get("title") or "") else None
        company = _value(job.get("companyname")) or jsonld.company_name(posting)
        url = canonical_url(job.get("url") or "")
        return JobRecord(
            external_id=raw.external_id,
            title=html_to_text(job.get("title") or "").strip(),
            company=company or raw.source.company_name or job.get("site") or "",
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=location,
            locations=[location] if location else [],
            source_url=url,
            apply_url=url,  # the apply button is on the job page
            salary=parse_salary_text(_value(job.get("salary"))),
            employment_type=jsonld.job_employment_type(posting),
            remote=remote,
            posted_at=jsonld.parse_date(str(posting.get("datePosted") or "").strip()),
        )


def _value(text: Any) -> str:
    value = str(text or "").strip()
    return "" if value.lower() in _NO_VALUE else value


def _job_url(link: str) -> str:
    """The feed sometimes drops the ".html" the job pages are served at."""
    parts = urlsplit(link)
    if parts.path and not parts.path.endswith(".html"):
        return link.replace(parts.path, f"{parts.path}.html", 1)
    return link
