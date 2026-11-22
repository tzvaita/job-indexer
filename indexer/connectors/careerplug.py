"""CareerPlug career sites ({company}.careerplug.com/jobs). See docs/connectors/careerplug.md."""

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

_SUB = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_JOB = re.compile(r"^/jobs/(\d+)/?$")
_PAGE = re.compile(r"[?&]page=(\d+)")
MAX_PAGES = 500


def _base(sub: str) -> str:
    if not _SUB.match(sub):
        raise IncompleteRun(f"'{sub}' is not a CareerPlug subdomain")
    return f"https://{sub}.careerplug.com"


class CareerPlugConnector(HtmlTemplateConnector):
    platform: ClassVar[str] = "careerplug"
    name: ClassVar[str] = "CareerPlug"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # JSON-LD baseSalary, when given
        "employment_type": True,  # JSON-LD employmentType
        "remote": False,  # only when the place says so
        "posted_at": True,  # JSON-LD datePosted
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description is on the job page

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(".careerplug.com") or host.count(".") != 2:
            return None
        sub = host.split(".")[0]
        if not _SUB.match(sub) or sub in ("www", "app", "help"):
            return None
        return SourceRef(platform=self.platform, identifier=sub, url=f"{_base(sub)}/jobs")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """`/jobs?page=N`, 30 a page; the paging links name the last page. Every page before
        the last must have jobs."""
        base = _base(source.identifier.lower())
        seen: set[str] = set()
        page, last = 1, 1
        while page <= min(last, MAX_PAGES):
            try:
                response = await ctx.get(
                    f"{base}/jobs", params={"page": page} if page > 1 else None
                )
            except FetchError as exc:
                if page == 1 and exc.status in (404, 410):
                    raise SourceNotFound(f"no CareerPlug site '{source.identifier}'") from exc
                raise IncompleteRun(f"page {page} failed: {exc}") from exc
            if page == 1 and urlsplit(str(response.url)).netloc != urlsplit(base).netloc:
                raise SourceNotFound(f"CareerPlug site '{source.identifier}' redirects away")
            doc = Selector(text=response.text)
            # Paging links may sit on <link rel="next"> or buttons, not only <a>.
            numbers = [
                int(n)
                for n in _PAGE.findall(" ".join(doc.xpath("//@href | //@data-href").getall()))
            ]
            last = max([last, *numbers])
            found = 0
            for href in doc.xpath('//a[starts-with(@href, "/jobs/")]/@href').getall():
                match = _JOB.match(urlsplit(href).path)
                if not match:
                    continue
                found += 1
                if match.group(1) not in seen:
                    seen.add(match.group(1))
                    yield RawJob(
                        source=source,
                        external_id=match.group(1),
                        data={"url": f"{base}/jobs/{match.group(1)}"},
                    )
            if not found and page < last:
                raise IncompleteRun(f"page {page} of {last} had no jobs")
            page += 1

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        response = await ctx.get(raw.data["url"])
        found = jsonld.job_postings(response.text)
        raw.detail = dict(found[0]) if found else {}
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        posting = raw.detail or {}
        locations = unique_locations(clean_location(p) for p in jsonld.locations(posting) if p)
        remote = jsonld.remote_status(posting)
        if remote is None and mentions_remote(*locations):
            remote = RemoteStatus.REMOTE
        url = canonical_url(raw.data["url"])
        description_html = str(posting.get("description") or "")
        return JobRecord(
            external_id=raw.external_id,
            title=html_to_text(str(posting.get("title") or "")).strip(),
            company=jsonld.company_name(posting)
            or raw.source.company_name
            or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=url,  # applications start on the job page
            salary=jsonld.salary(posting),
            employment_type=jsonld.job_employment_type(posting),
            remote=remote,
            posted_at=jsonld.parse_date(posting.get("datePosted")),
        )
