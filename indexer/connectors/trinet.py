"""TriNet Hire career pages (app.trinethire.com/companies/{id}-{slug}/jobs). See
docs/connectors/trinet.md.

Checked live on 2026-11-28 (TriNet Cloud, Ozeka, Summit Technologies and others found by
web search): every page answers plain clients and rung 2 with a Cloudflare JavaScript
check, which passes by itself in the headless browser (rung 5), sending our own user
agent. The company page lists every open job on one page (Summit Technologies: 50,
grouped by state), linking `/companies/{company}/jobs/{id}-{slug}`. Job pages have no
JSON-LD; they are read from the template: `h3.job-name`, the `ul.job-meta` list (place,
category, type, salary) and `div.job-descr`. Unknown companies and removed jobs
answer 404.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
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
    employment_type,
    html_to_text,
    mentions_remote,
    parse_salary_text,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

HOST = "app.trinethire.com"
_COMPANY = re.compile(r"^\d+(-[a-z0-9-]+)?$")
_JOB = re.compile(r"^/companies/[^/]+/jobs/(?P<id>\d+)(-[^/]*)?/?$")
GONE = frozenset({404, 410})


class TriNetConnector(Connector):
    platform: ClassVar[str] = "trinet"
    name: ClassVar[str] = "TriNet Hire"
    family: ClassVar[str] = "html_template"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # "Salary:" in the job's details, when the employer gives one
        "employment_type": True,  # "Type:"
        "remote": False,
        "posted_at": False,
        "requisition_id": False,
    }
    # Browser pages load their own scripts too (counted per run); keep the pace low.
    transport = Transport(client="browser", rate_per_host=0.5)
    has_detail = True

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        segments = [s for s in parts.path.split("/") if s]
        if parts.netloc.lower() != HOST or len(segments) < 2 or segments[0] != "companies":
            return None
        company = segments[1].lower()
        if not _COMPANY.match(company):
            return None
        return SourceRef(platform=self.platform, identifier=company, url=self._home(company))

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        if not _COMPANY.match(source.identifier):
            raise IncompleteRun(f"'{source.identifier}' is not a TriNet Hire company")
        try:
            response = await ctx.get(self._home(source.identifier))
        except FetchError as exc:
            if exc.status in GONE:
                raise SourceNotFound(f"no TriNet Hire company '{source.identifier}'") from exc
            raise IncompleteRun(f"careers page failed: {exc}") from exc
        doc = Selector(text=response.text)
        if not doc.xpath("//body[contains(@class, 'career_site')]"):
            raise IncompleteRun("not a TriNet Hire careers page")
        seen: set[str] = set()
        for href in doc.xpath("//a/@href").getall():
            path = urlsplit(href).path
            found = _JOB.match(path)
            if found and found.group("id") not in seen:
                seen.add(found.group("id"))
                yield RawJob(
                    source=source,
                    external_id=found.group("id"),
                    data={"url": f"https://{HOST}{path}"},
                )

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        response = await ctx.get(raw.data["url"], allow=GONE)
        if response.status_code in GONE:
            raw.detail = {"status": response.status_code}
            return raw
        raw.detail = {"status": response.status_code, **parse_job_page(response.text)}
        return raw

    def is_gone(self, raw: RawJob) -> bool:
        return bool(raw.detail) and raw.detail.get("status") in GONE

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.detail or {}
        description_html = job.get("description_html") or ""
        location = clean_location(job.get("location") or "") or ""
        url = canonical_url(raw.data["url"])
        return JobRecord(
            external_id=raw.external_id,
            title=job.get("title") or "",
            company=job.get("company") or raw.source.company_name or "",
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=location,
            locations=[location] if location else [],
            source_url=url,
            apply_url=url,  # the application form opens from the job page
            salary=parse_salary_text(job.get("salary"), dollar_currency="USD"),  # US only
            employment_type=employment_type(job.get("type")),
            remote=RemoteStatus.REMOTE if mentions_remote(location) else None,
        )

    @staticmethod
    def _home(company: str) -> str:
        return f"https://{HOST}/companies/{company}/jobs"


def parse_job_page(html: str) -> dict[str, Any]:
    doc = Selector(text=html)
    meta: dict[str, str] = {}
    location = ""
    for item in doc.css("ul.job-meta > li"):
        label = (item.css("strong::text").get() or "").strip().rstrip(":").lower()
        value = " ".join(t.strip() for t in item.xpath("./text()").getall() if t.strip())
        if label:
            meta[label] = value
        elif item.css(".map-pin-icon") and not location:
            location = value
    company = doc.css("header img.image-header::attr(alt)").get() or ""
    if not company:
        link = doc.css(".header-links a::text").get() or ""
        company = re.sub(r"^\s*Jobs at\s+", "", link).strip()
    return {
        "title": " ".join((doc.css("h3.job-name::text").get() or "").split()),
        "company": company.strip(),
        "location": location,
        "type": meta.get("type", ""),
        "category": meta.get("category", ""),
        "salary": meta.get("salary", ""),
        "description_html": (doc.css("div.job-descr").get() or "").strip(),
    }
