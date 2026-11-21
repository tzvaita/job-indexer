"""Jobvite career sites (jobs.jobvite.com). See docs/connectors/jobvite.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import ClassVar
from urllib.parse import quote, urlsplit

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.html_template import HtmlTemplateConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    html_to_text,
    jsonld,
    mentions_remote,
    parse_salary_text,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

SITE = "https://jobs.jobvite.com"
_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_JOB_ID = re.compile(r"/job/([A-Za-z0-9_-]+)")
_RANGE = re.compile(r"\b(\d+)\s*-\s*(\d+)\s+of\s+(\d+)\b")
_GENERIC_PLACE = re.compile(r"^\d+\s+Locations?$", re.IGNORECASE)
BOUNDARY_RETRIES = 3


class JobviteConnector(HtmlTemplateConnector):
    platform: ClassVar[str] = "jobvite"
    name: ClassVar[str] = "Jobvite"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # JSON-LD baseSalary, when filled
        "employment_type": True,  # JSON-LD employmentType, when given
        "remote": False,  # only when the location says so
        "posted_at": True,  # JSON-LD datePosted
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description is on the job page

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        segments = [s for s in parts.path.split("/") if s]
        if parts.netloc.lower() != "jobs.jobvite.com" or not segments:
            return None
        company = segments[0].lower()
        if not _SEGMENT.match(company) or company in {"search", "job", "careers"}:
            return None
        return SourceRef(platform=self.platform, identifier=company, url=f"{SITE}/{company}")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Search pages `?p=0..`, 50 rows each, each stating its range ("51-100 of 232").

        The list is sorted without a tie-breaker, so a job can show on both sides of a
        page boundary while another shows on neither; boundary pages are read again
        until every job is found, else the run fails.
        """
        jobs: dict[str, dict[str, str]] = {}
        ranges: dict[int, tuple[int, int]] = {}
        repeats: set[int] = set()
        total, page, expected = None, 0, 1
        while True:
            rows, start, end, page_total = await self._page(source, ctx, page)
            if page_total == 0:
                if page == 0:
                    return  # no open jobs
                raise IncompleteRun("the list emptied while being read")
            if total is None:
                total = page_total
            if page_total != total or start != expected or len(rows) != end - start + 1:
                raise IncompleteRun(
                    f"page {page} said {start}-{end} of {page_total} with {len(rows)} rows "
                    f"(expected to start at {expected} of {total})"
                )
            ranges[page] = (start, end)
            for job_id, row in rows:
                if job_id in jobs:
                    repeats.add(page)
                jobs.setdefault(job_id, row)
            if end >= total:
                break
            expected, page = end + 1, page + 1
        boundary = sorted({p for r in repeats for p in (r - 1, r)})
        for _ in range(BOUNDARY_RETRIES):
            if len(jobs) >= total:
                break
            for page in boundary:
                rows, start, end, page_total = await self._page(source, ctx, page)
                if page_total != total or (start, end) != ranges[page]:
                    raise IncompleteRun(f"page {page} changed while being re-read")
                for job_id, row in rows:
                    jobs.setdefault(job_id, row)
        if len(jobs) < total:
            raise IncompleteRun(f"found {len(jobs)} of {total} jobs")
        for job_id, row in jobs.items():
            yield RawJob(source=source, external_id=job_id, data=row)

    async def _page(
        self, source: SourceRef, ctx: FetchContext, page: int
    ) -> tuple[list[tuple[str, dict[str, str]]], int, int, int]:
        try:
            response = await ctx.get(
                f"{SITE}/{quote(source.identifier)}/search", params={"p": page}
            )
        except FetchError as exc:
            if exc.status == 404 and page == 0:
                raise SourceNotFound(f"no Jobvite site '{source.identifier}'") from exc
            raise IncompleteRun(f"search page {page} failed: {exc}") from exc
        doc = Selector(text=response.text)
        title = doc.xpath("string(//title)").get() or ""
        if page == 0 and "Job Seeker FAQs" in title:  # unknown or closed company
            raise SourceNotFound(f"no Jobvite site '{source.identifier}'")
        rows = []
        for link in doc.xpath('//a[contains(@href, "/job/")]'):
            match = _JOB_ID.search(link.attrib.get("href", ""))
            if not match:
                continue
            cells = [
                " ".join(t.split())
                for t in link.xpath("ancestor::tr[1]/td[position() > 1]//text()").getall()
                if t.strip()
            ]
            place = cells[-1] if cells else ""
            rows.append(
                (
                    match.group(1),
                    {
                        "title": " ".join(link.xpath("string(.)").get("").split()),
                        "location": "" if _GENERIC_PLACE.match(place) else place,
                    },
                )
            )
        found = _RANGE.search(" ".join(doc.css(".jv-pagination-text").xpath("string(.)").getall()))
        if not found:
            found = _RANGE.search(response.text)
        if not found:
            return rows, (1 if rows else 0), len(rows), len(rows)  # small lists show no range
        start, end, total = (int(n) for n in found.groups())
        return rows, start, end, total

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        url = f"{SITE}/{quote(raw.source.identifier)}/job/{raw.external_id}"
        response = await ctx.get(url)
        found = jsonld.job_postings(response.text)
        detail = dict(found[0]) if found else {}
        doc = Selector(text=response.text)
        if not str(detail.get("description") or "").strip():
            block = doc.css(".jv-job-detail-description")
            detail["description"] = "".join(block.xpath("./node()").getall()).strip()
        detail["meta_locations"], detail["meta_salary"] = _meta(doc)
        raw.detail = detail
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        page = raw.detail or {}
        description_html = str(page.get("description") or "")
        locations = unique_locations(
            [*jsonld.locations(page), *(page.get("meta_locations") or []), job.get("location")]
        )
        url = f"{SITE}/{quote(raw.source.identifier)}/job/{raw.external_id}"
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
            apply_url=canonical_url(f"{url}/apply"),
            salary=jsonld.salary(page) or parse_salary_text(page.get("meta_salary")),
            employment_type=jsonld.job_employment_type(page),
            remote=remote,
            posted_at=jsonld.parse_date(page.get("datePosted")),
        )


def _meta(doc: Selector) -> tuple[list[str], str | None]:
    """The job page's meta line: "Department | City, Region | City, Region" and an
    optional "Salary: USD 70000.00 - 90000.00 Annually". Used when there is no JSON-LD."""
    block = doc.css(".jv-job-detail-meta").get() or ""
    head, _, tail = block.partition("<br")
    segments = [
        " ".join(Selector(text=part).xpath("string(.)").get("").split())
        for part in re.split(r'<span class="jv-inline-separator">\s*</span>', head)
    ]
    segments = [seg for seg in segments if seg]
    places = segments[1:] if len(segments) > 1 else segments
    salary = re.search(r"Salary:\s*([^<]+)", tail)
    return places, (salary.group(1).strip() if salary else None)
