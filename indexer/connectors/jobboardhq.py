"""jobBoardHQ boards ({board}.jobboardhq.com, or a board's own domain). See
docs/connectors/jobboardhq.md.

The boards have no sitemap and an empty Atom feed. Their search page (`/search`) is an
ASP.NET WebForms page that lists every open job, paged by form postbacks: the page's own
form is posted back with `__EVENTTARGET=Page` and the page number. One postback first
switches it to 100 rows a page. Each job page carries `JobPosting` JSON-LD, read by the
JSON-LD board family (detail, closure signals, normalising).

A search shows at most "the top N jobs" (500 on the boards seen); a board over that can't
be read in full, so its runs fail rather than close jobs that are only hidden.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import ClassVar
from urllib.parse import urljoin, urlsplit

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef
from indexer.connectors.families.jsonld import GONE_STATUSES, JsonLdBoardConnector
from indexer.normalise import jsonld
from indexer.transport import FetchContext, FetchError

# /job/vcqfmf/qa-automation-analyst/toronto/on/canada
_JOB = re.compile(r"^/job/(?P<id>[a-z0-9]+)(/|$)", re.I)
_PAGE_LINK = re.compile(r"__doPostBack\(\s*'Page'\s*,\s*'(\d+)'\s*\)")
# The job page's Apply button: window.open(&#39;/applyredirect/vcqfmf&#39;, ...) (quotes
# entity-encoded), which forwards to the employer's own application page.
_APPLY = re.compile(r"(/applyredirect/[A-Za-z0-9]+)\b")
_CAP = re.compile(r"Only the top ([\d,]+) jobs", re.I)
PAGE_ROWS_FIELD = "ctl00$MainContent$ddlPageRows"
PAGE_ROWS = "100"
MAX_PAGES = 100
# Vendor hosts that are not boards (from certificate logs, 2026-11-26).
NOT_BOARDS = frozenset({"www", "admin", "crm", "delivery", "demo", "sva-dev"})


def form_fields(doc: Selector) -> dict[str, str]:
    """What a browser would send for the page's form: hidden and text inputs, checked
    boxes and the selected option of each select. Buttons are left out."""
    fields: dict[str, str] = {}
    for field in doc.css("form#form1 input"):
        name = field.attrib.get("name")
        kind = field.attrib.get("type", "text").lower()
        if not name or kind in ("submit", "button", "image", "reset", "file"):
            continue
        if kind in ("checkbox", "radio"):
            if "checked" in field.attrib:
                fields[name] = field.attrib.get("value", "on")
            continue
        fields[name] = field.attrib.get("value", "")
    for select in doc.css("form#form1 select"):
        name = select.attrib.get("name")
        if name:
            value = select.css("option[selected]::attr(value)").get()
            fields[name] = (
                value if value is not None else (select.css("option::attr(value)").get() or "")
            )
    return fields


def last_page(html: str) -> int:
    return max([1, *(int(n) for n in _PAGE_LINK.findall(html))])


def current_page(doc: Selector) -> int | None:
    text = (doc.css(".pagerCurrentPage::text").get() or "").strip()
    return int(text) if text.isdigit() else None


class JobBoardHqConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "jobboardhq"
    name: ClassVar[str] = "jobBoardHQ"
    job_path: ClassVar[re.Pattern[str]] = _JOB
    hosted_suffixes: ClassVar[tuple[str, ...]] = (".jobboardhq.com",)

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(".jobboardhq.com") or host.count(".") != 2:
            return None
        if host.split(".")[0] in NOT_BOARDS:
            return None
        return SourceRef(platform=self.platform, identifier=host, url=f"https://{host}/search")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """GET /search, post back for 100 rows a page, then post back each page up to the
        last one the pager names. Every page must be the one asked for and have jobs."""
        origin = self._origin(source)
        try:
            response = await ctx.get(f"{origin}/search")
        except FetchError as exc:
            if exc.status in GONE_STATUSES:
                raise SourceNotFound(f"no jobBoardHQ board at {origin}") from exc
            raise IncompleteRun(f"search page failed: {exc}") from exc
        url = str(response.url)  # a board may redirect to www.
        doc = Selector(text=response.text)
        if not doc.css("form#form1"):
            raise SourceNotFound(f"{origin}/search is not a jobBoardHQ search page")
        self._check_cap(response.text)
        if doc.css(f'select[name="{PAGE_ROWS_FIELD}"] option[value="{PAGE_ROWS}"]'):
            fields = form_fields(doc)
            if fields.get(PAGE_ROWS_FIELD) != PAGE_ROWS:
                fields.update(
                    {
                        PAGE_ROWS_FIELD: PAGE_ROWS,
                        "__EVENTTARGET": PAGE_ROWS_FIELD,
                        "__EVENTARGUMENT": "",
                    }  # fmt: skip
                )
                response = await self._post(url, fields, ctx, page=1)
                doc = Selector(text=response.text)
                self._check_cap(response.text)

        seen: set[str] = set()
        page, last = 1, last_page(response.text)
        while True:
            if page > 1 and current_page(doc) != page:
                raise IncompleteRun(f"asked for page {page}, got page {current_page(doc)}")
            found = 0
            for row in doc.css("#jobList .listRow"):
                href = row.css(".title a::attr(href)").get() or ""
                job_url = urljoin(url, href)
                job_id = self.job_id(job_url)
                if not job_id:
                    continue
                found += 1
                if job_id in seen:
                    continue  # a featured job shown again on a later page
                seen.add(job_id)
                line = [s.strip() for s in row.css(".company span::text").getall()]
                yield RawJob(
                    source=source,
                    external_id=job_id,
                    data={
                        "url": job_url,
                        # Listing fields, so an edited job's page is read again.
                        "title": " ".join(row.css(".title a::text").get("").split()),
                        "lastmod": " ".join(s for s in line if s and s != "-"),
                    },
                )
            if not found and (page < last or page > 1):
                raise IncompleteRun(f"page {page} of {last} had no jobs")
            last = max(last, last_page(response.text))
            if page >= last:
                return
            if page >= MAX_PAGES:
                raise IncompleteRun(f"more than {MAX_PAGES} pages")
            page += 1
            fields = form_fields(doc)
            fields.update({"__EVENTTARGET": "Page", "__EVENTARGUMENT": str(page)})
            response = await self._post(url, fields, ctx, page=page)
            doc = Selector(text=response.text)

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        response = await ctx.get(raw.data["url"], allow=GONE_STATUSES)
        ok = response.status_code == 200
        found = jsonld.job_postings(response.text) if ok else []
        apply = _APPLY.search(response.text) if ok else None
        raw.detail = {
            "status": response.status_code,
            "posting": dict(found[0]) if found else None,
            "final_url": str(response.url),
            "apply_url": urljoin(str(response.url), apply.group(1)) if apply else None,
        }
        return raw

    def apply_url(self, raw: RawJob, posting: dict) -> str | None:
        return (raw.detail or {}).get("apply_url")

    @staticmethod
    def _check_cap(html: str) -> None:
        cap = _CAP.search(html)
        if cap:
            raise IncompleteRun(
                f"the board shows only the top {cap.group(1)} jobs; the rest can't be listed"
            )

    @staticmethod
    async def _post(url: str, fields: dict[str, str], ctx: FetchContext, *, page: int):
        try:
            return await ctx.post_form(url, fields, headers={"Referer": url})
        except FetchError as exc:
            raise IncompleteRun(f"page {page} failed: {exc}") from exc
