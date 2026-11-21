"""SmartRecruiters career sites. See docs/connectors/smartrecruiters.md."""

from __future__ import annotations

import html
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import quote, urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import canonical_url, clean_location, employment_type, html_to_text
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

API = "https://api.smartrecruiters.com/v1/companies"
JOBS = "https://jobs.smartrecruiters.com"
PAGE_SIZE = 100  # the API's maximum
# Job ad sections in reading order; the HTML text of each is joined under its title.
SECTIONS = ("companyDescription", "jobDescription", "qualifications", "additionalInformation")
_HOSTS = {"careers.smartrecruiters.com", "jobs.smartrecruiters.com"}


class SmartRecruitersConnector(PublicFeedConnector):
    platform: ClassVar[str] = "smartrecruiters"
    name: ClassVar[str] = "SmartRecruiters"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,  # not in the public posting API
        "employment_type": True,  # typeOfEmployment
        "remote": True,  # location.remote / location.hybrid
        "posted_at": True,  # releasedDate
        "requisition_id": True,  # refNumber
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = True  # the description and URLs are only in the per-posting call

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        segments = [s for s in parts.path.split("/") if s]
        company: str | None = None
        if host in _HOSTS and segments:
            company = segments[0]
        elif host == "api.smartrecruiters.com" and segments[:2] == ["v1", "companies"]:
            company = segments[2] if len(segments) > 2 else None
        if not company or company.lower() in {"external-referrals", "oneclick-ui"}:
            return None
        company = company.lower()  # company identifiers are case-insensitive
        return SourceRef(
            platform=self.platform,
            identifier=company,
            url=f"https://careers.smartrecruiters.com/{quote(company)}",
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Page by offset until totalFound; fail the run if fewer postings came back.

        An unknown company is not an error here: the API answers 200 with zero postings.
        """
        url = f"{API}/{quote(source.identifier)}/postings"
        offset, total = 0, None
        seen: set[str] = set()
        while total is None or offset < total:
            try:
                page = await ctx.get_json(url, params={"limit": PAGE_SIZE, "offset": offset})
            except FetchError as exc:
                raise IncompleteRun(f"page at offset={offset} failed: {exc}") from exc
            content = page.get("content") if isinstance(page, dict) else None
            if not isinstance(content, list) or not isinstance(page.get("totalFound"), int):
                raise IncompleteRun(f"unexpected response shape at offset={offset}")
            total = page["totalFound"]
            for job in content:
                job_id = str(job.get("id") or "")
                if not job_id:
                    raise IncompleteRun(f"posting without id at offset={offset}")
                if job_id in seen or job.get("visibility", "PUBLIC") != "PUBLIC":
                    continue
                seen.add(job_id)
                yield RawJob(source=source, external_id=job_id, data=job)
            if not content:
                break
            offset += len(content)
        if len(seen) < (total or 0):
            raise IncompleteRun(f"got {len(seen)} postings, the API reported {total}")

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        url = raw.data.get("ref") or (
            f"{API}/{quote(raw.source.identifier)}/postings/{quote(raw.external_id)}"
        )
        raw.detail = await ctx.get_json(url)
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        description_html = _description_html(detail)
        loc = job.get("location") or detail.get("location") or {}
        location = clean_location(loc.get("fullLocation")) or clean_location(
            ", ".join(p for p in (loc.get("city"), loc.get("region"), loc.get("country")) if p)
        )
        company = job.get("company") or {}
        company_id = company.get("identifier") or raw.source.identifier
        fallback_url = f"{JOBS}/{quote(company_id)}/{raw.external_id}"
        source_url = detail.get("postingUrl") or fallback_url
        return JobRecord(
            external_id=raw.external_id,
            title=job.get("name") or "",
            company=company.get("name") or raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=location,
            locations=[location] if location else [],
            source_url=source_url,
            apply_url=canonical_url(detail.get("applyUrl") or source_url),
            employment_type=employment_type(
                (job.get("typeOfEmployment") or {}).get("id")
                or (job.get("typeOfEmployment") or {}).get("label")
            ),
            remote=_remote(loc),
            posted_at=_parse_time(job.get("releasedDate")),
            requisition_id=(job.get("refNumber") or None),
        )


def _description_html(detail: dict[str, Any]) -> str:
    sections = ((detail.get("jobAd") or {}).get("sections")) or {}
    parts = []
    for key in SECTIONS:
        section = sections.get(key) or {}
        text = (section.get("text") or "").strip()
        if not text:
            continue
        title = html.escape(section.get("title") or "")
        parts.append(f"<h3>{title}</h3>\n{text}" if title else text)
    return "\n".join(parts)


def _remote(loc: dict[str, Any]) -> RemoteStatus | None:
    """The API states both flags; both false means on site."""
    if loc.get("remote") is True:
        return RemoteStatus.REMOTE
    if loc.get("hybrid") is True:
        return RemoteStatus.HYBRID
    if loc.get("remote") is False and loc.get("hybrid") is False:
        return RemoteStatus.ONSITE
    return None


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
