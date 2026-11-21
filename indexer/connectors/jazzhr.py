"""JazzHR career sites (applytojob.com). See docs/connectors/jazzhr.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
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
_JOB_LINK = re.compile(r"/apply/jobs/details/([A-Za-z0-9]+)")


def _base(company: str) -> str:
    return f"https://{company}.applytojob.com"


class JazzHRConnector(HtmlTemplateConnector):
    platform: ClassVar[str] = "jazzhr"
    name: ClassVar[str] = "JazzHR"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # JSON-LD baseSalary, when given
        "employment_type": True,  # JSON-LD employmentType
        "remote": False,  # only when the location or JSON-LD says so
        "posted_at": True,  # JSON-LD datePosted
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = True  # the description is on the job page

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(".applytojob.com") or host.count(".") != 2:
            return None
        company = host.split(".")[0]
        if company in {"www", "app"} or not _SUBDOMAIN.match(company):
            return None
        return SourceRef(platform=self.platform, identifier=company, url=f"{_base(company)}/apply")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """One server-rendered page lists every job (each link appears twice: table and
        mobile layout). No paging."""
        try:
            response = await ctx.get(f"{_base(source.identifier)}/apply/jobs/")
        except FetchError as exc:
            raise IncompleteRun(f"job list failed: {exc}") from exc
        if urlsplit(str(response.url)).netloc.lower() != f"{source.identifier}.applytojob.com":
            raise SourceNotFound(f"no JazzHR site '{source.identifier}'")  # sent to jazzhr.com
        page = Selector(text=response.text)
        if "Inactive Career Page" in (page.xpath("string(//title)").get() or ""):
            raise SourceNotFound(f"JazzHR site '{source.identifier}' is inactive")
        if not page.css("a.job_title_link, .jobs_row, #resumator-jobs, .job_search_options_column"):
            raise IncompleteRun("job list page without the JazzHR template")
        seen: set[str] = set()
        for link in page.xpath('//a[contains(@href, "/apply/jobs/details/")]'):
            match = _JOB_LINK.search(link.attrib.get("href", ""))
            if not match or match.group(1) in seen:
                continue
            job_id = match.group(1)
            seen.add(job_id)
            cells = [
                " ".join(t.split())
                for t in link.xpath("ancestor::tr[1]/td//text()").getall()
                if t.strip()
            ]
            title = " ".join(link.xpath("string(.)").get("").split())
            yield RawJob(
                source=source,
                external_id=job_id,
                data={"title": title, "location": cells[-1] if len(cells) > 1 else ""},
            )

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        response = await ctx.get(
            f"{_base(raw.source.identifier)}/apply/jobs/details/{raw.external_id}"
        )
        found = jsonld.job_postings(response.text)
        detail = dict(found[0]) if found else {}
        if not str(detail.get("description") or "").strip():
            # Some pages carry only an Organization block: read the description itself.
            block = Selector(text=response.text).css("#job_description_wrapper .job_description")
            detail["description"] = "".join(block.xpath("./node()").getall()).strip()
        raw.detail = detail
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        page = raw.detail or {}
        description_html = str(page.get("description") or "")
        locations = unique_locations([job.get("location"), *jsonld.locations(page)])
        url = page.get("url") or f"{_base(raw.source.identifier)}/apply/{raw.external_id}"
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
            apply_url=canonical_url(url),  # the form is on the job page
            salary=jsonld.salary(page),
            employment_type=jsonld.job_employment_type(page),
            remote=remote,
            posted_at=jsonld.parse_date(page.get("datePosted")),
        )
