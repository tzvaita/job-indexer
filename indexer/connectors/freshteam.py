"""Freshteam career pages ({company}.freshteam.com/jobs). See docs/connectors/freshteam.md."""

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

_COMPANY = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_JOB = re.compile(r"^/jobs/(?P<id>[A-Za-z0-9_-]{8,})(/[^/?#]*)?$")


def _base(company: str) -> str:
    if not _COMPANY.match(company):
        raise IncompleteRun(f"'{company}' is not a Freshteam company name")
    return f"https://{company}.freshteam.com"


class FreshteamConnector(HtmlTemplateConnector):
    platform: ClassVar[str] = "freshteam"
    name: ClassVar[str] = "Freshteam"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,
        "employment_type": True,  # JSON-LD employmentType
        "remote": True,  # JSON-LD "remote"
        "posted_at": True,  # JSON-LD datePosted
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description is on the job page

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(".freshteam.com") or host.count(".") != 2:
            return None
        company = host.split(".")[0]
        if not _COMPANY.match(company) or company in ("www", "support"):
            return None
        return SourceRef(platform=self.platform, identifier=company, url=f"{_base(company)}/jobs")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The server-rendered `/jobs` page links every open job; no paging."""
        base = _base(source.identifier.lower())
        try:
            response = await ctx.get(f"{base}/jobs")
        except FetchError as exc:
            if exc.status in (404, 410):
                raise SourceNotFound(f"no Freshteam careers page '{source.identifier}'") from exc
            raise IncompleteRun(f"careers page failed: {exc}") from exc
        page = Selector(text=response.text)
        if page.css(".invalid-domain-wrapper"):  # "We couldn't find …", served as 200
            raise SourceNotFound(f"no Freshteam careers page '{source.identifier}'")
        seen: set[str] = set()
        for link in page.xpath('//a[starts-with(@href, "/jobs/")]'):
            href = link.attrib.get("href", "")
            found = _JOB.match(urlsplit(href).path)
            if not found or found.group("id") in seen:
                continue
            seen.add(found.group("id"))
            yield RawJob(
                source=source, external_id=found.group("id"), data={"url": f"{base}{href}"}
            )
        if not seen and not page.css("body"):
            raise IncompleteRun("careers page without a body")

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        response = await ctx.get(raw.data["url"])
        found = jsonld.job_postings(response.text)
        raw.detail = dict(found[0]) if found else {}
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        posting = raw.detail or {}
        locations = unique_locations(clean_location(p) for p in jsonld.locations(posting) if p)
        remote = jsonld.remote_status(posting)
        if remote is None and str(posting.get("remote")).lower() == "true":
            remote = RemoteStatus.REMOTE
        if remote is None and mentions_remote(*locations):
            remote = RemoteStatus.REMOTE
        if not locations and remote == RemoteStatus.REMOTE:
            locations = ["Remote"]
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
            employment_type=jsonld.job_employment_type(posting),
            remote=remote,
            posted_at=jsonld.parse_date(posting.get("datePosted")),
        )
