"""Paylocity career sites (recruiting.paylocity.com). See docs/connectors/paylocity.md."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any, ClassVar
from urllib.parse import urlsplit

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.hidden_json import HiddenJsonConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    employment_type,
    html_to_text,
    jsonld,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

SITE = "https://recruiting.paylocity.com/Recruiting/Jobs"
_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_PAGE_DATA = re.compile(r"window\.pageData\s*=\s*(\{.*?\});\s*\n", re.S)


class PaylocityConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "paylocity"
    name: ClassVar[str] = "Paylocity"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,  # only inside the description text
        "employment_type": True,  # JSON-LD employmentType, when given
        "remote": True,  # IsRemote (true only)
        "posted_at": True,  # PublishedDate
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the full description is on the job page

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        if parts.netloc.lower() != "recruiting.paylocity.com":
            return None
        segments = [s.lower() for s in parts.path.split("/") if s]
        guid = next((s for s in segments if _GUID.match(s)), None)
        if not guid:
            return None
        return SourceRef(platform=self.platform, identifier=guid, url=f"{SITE}/All/{guid}")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The careers page embeds every job as `window.pageData` JSON. No paging."""
        try:
            response = await ctx.get(f"{SITE}/All/{source.identifier}")
        except FetchError as exc:
            raise IncompleteRun(f"careers page failed: {exc}") from exc
        if urlsplit(str(response.url)).path.rstrip("/").endswith("JobNotFound"):
            raise SourceNotFound(f"no Paylocity careers page '{source.identifier}'")
        match = _PAGE_DATA.search(response.text)
        if not match:
            raise IncompleteRun("careers page without its pageData")
        try:
            data = json.loads(match.group(1))
        except ValueError as exc:
            raise IncompleteRun("pageData is not JSON") from exc
        jobs = data.get("Jobs")
        if not isinstance(jobs, list):
            raise IncompleteRun("pageData without a Jobs list")
        for job in jobs:
            job_id = str(job.get("JobId") or "")
            if not job_id:
                raise IncompleteRun("job without JobId")
            if job.get("IsInternal"):
                continue  # internal postings aren't public
            yield RawJob(
                source=source,
                external_id=job_id,
                data={**job, "company": data.get("ModuleTitle")},
            )

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        response = await ctx.get(f"{SITE}/Details/{raw.external_id}")
        found = jsonld.job_postings(response.text)
        page = found[0] if found else {}
        detail = {k: page.get(k) for k in ("description", "employmentType", "baseSalary")}
        # Some pages carry no JSON-LD; their labelled sections hold the same text.
        sections = _sections(Selector(text=response.text))
        if not str(detail.get("description") or "").strip():
            detail["description"] = sections.get("description", "")
        detail["job_type"] = Selector(text=sections.get("job type", "")).xpath("string(.)").get()
        raw.detail = detail
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        description_html = str(detail.get("description") or "")
        locations = unique_locations(
            [_place(job.get("JobLocation") or {}), job.get("LocationName")]
        )
        if job.get("ShouldDisplayLocation") is False:
            locations = []
        remote = RemoteStatus.REMOTE if job.get("IsRemote") is True else None
        if not locations and remote:
            locations = ["Remote"]
        url = f"{SITE}/Details/{raw.external_id}"
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("JobTitle") or "").strip(),
            company=job.get("company") or raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=clean_location(locations[0]) if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(f"{SITE}/Apply/{raw.external_id}"),
            salary=jsonld.salary(detail),
            employment_type=jsonld.job_employment_type(detail)
            or employment_type(detail.get("job_type")),
            remote=remote,
            posted_at=jsonld.parse_date(job.get("PublishedDate")),
        )


def _place(loc: dict[str, Any]) -> str:
    return ", ".join(p for p in (loc.get("City"), loc.get("State"), loc.get("Country")) if p)


def _sections(doc: Selector) -> dict[str, str]:
    """The job page's labelled blocks: a `.job-listing-header` ("Job Type", "Description")
    followed by a div with its content. Header text, lower-cased → inner HTML."""
    found = {}
    for header in doc.css(".job-preview-details .job-listing-header"):
        label = " ".join(header.xpath("string(.)").get("").split()).lower()
        body = header.xpath("following-sibling::div[1]")
        if label and body and label not in found:
            found[label] = "".join(body.xpath("./node()").getall()).strip()
    return found
