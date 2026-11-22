"""Rival (formerly SilkRoad) career sites (jobs.silkroad.com/{company}/Careers). See
docs/connectors/rival.md."""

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
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

SITE = "https://jobs.silkroad.com"
_COMPANY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_PAGE = re.compile(r"[?&]page=(\d+)")
MAX_PAGES = 400


def _base(company: str) -> str:
    if not _COMPANY.match(company):
        raise IncompleteRun(f"'{company}' is not a Rival company key")
    return f"{SITE}/{quote(company)}/Careers"


class RivalConnector(HtmlTemplateConnector):
    platform: ClassVar[str] = "rival"
    name: ClassVar[str] = "Rival"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # JSON-LD baseSalary, when given
        "employment_type": True,  # JSON-LD employmentType
        "remote": False,  # only when the place says so
        "posted_at": True,  # JSON-LD datePosted
        "requisition_id": True,  # JSON-LD identifier
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description is on the job page

    def detect(self, url: str) -> SourceRef | None:
        """`jobs.silkroad.com/{company}/Careers` (company keys keep their case)."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        segments = [s for s in parts.path.split("/") if s]
        if parts.netloc.lower() != "jobs.silkroad.com" or len(segments) < 2:
            return None
        if segments[1].lower() != "careers" or not _COMPANY.match(segments[0]):
            return None
        return SourceRef(platform=self.platform, identifier=segments[0], url=_base(segments[0]))

    def _company(self, source: SourceRef) -> str:
        # Stored identifiers are lower-cased; the site doesn't mind the case of the key.
        return source.identifier

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """`/{company}/Careers?page=N`, 25 a page; the paging links name the last page, and
        every page before it must have jobs."""
        base = _base(self._company(source))
        path_prefix = urlsplit(base).path + "/jobs/"
        seen: set[str] = set()
        page, last = 1, 1
        while page <= min(last, MAX_PAGES):
            try:
                response = await ctx.get(base, params={"page": page})
            except FetchError as exc:
                if page == 1 and exc.status in (404, 410):
                    raise SourceNotFound(f"no Rival site '{source.identifier}'") from exc
                raise IncompleteRun(f"page {page} failed: {exc}") from exc
            doc = Selector(text=response.text)
            hrefs = doc.xpath("//a/@href").getall()
            # Paging links may sit on <link rel="next"> or buttons, not only <a>.
            paging = " ".join(doc.xpath("//@href | //@data-href").getall())
            last = max([last, *(int(n) for n in _PAGE.findall(paging))])
            found = 0
            for href in hrefs:
                path = urlsplit(href).path
                if path.lower().startswith(path_prefix.lower()):
                    job_id = path.rstrip("/").rsplit("/", 1)[-1]
                    if not job_id.isdigit():
                        continue
                    found += 1
                    if job_id not in seen:
                        seen.add(job_id)
                        yield RawJob(
                            source=source, external_id=job_id, data={"url": f"{base}/jobs/{job_id}"}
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
        identifier = posting.get("identifier")
        requisition = identifier.get("value") if isinstance(identifier, dict) else None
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
            requisition_id=str(requisition) if requisition else None,
        )
