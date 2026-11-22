"""Paycor recruiting career pages (recruitingbypaycor.com). See docs/connectors/paycor.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import ClassVar
from urllib.parse import parse_qs, urlsplit

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.html_template import HtmlTemplateConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    html_to_text,
    mentions_remote,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

SITE = "https://recruitingbypaycor.com/career"
_ID = re.compile(r"^[0-9a-f]{32}$")
_JOB = re.compile(r"JobIntroduction\.action\?[^\"'<>\s]*")


def _cell(doc: Selector, cell: str) -> str:
    return " ".join(doc.css(f"#{cell}").xpath("string(.)").get("").split())


class PaycorConnector(HtmlTemplateConnector):
    platform: ClassVar[str] = "paycor"
    name: ClassVar[str] = "Paycor"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,
        "employment_type": False,
        "remote": False,  # only when the place says so
        "posted_at": False,
        "requisition_id": True,  # "Job Id"
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description is on the job page

    def detect(self, url: str) -> SourceRef | None:
        """`recruitingbypaycor.com/career/CareerHome.action?clientId={32 hex}`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        if parts.netloc.lower() not in ("recruitingbypaycor.com", "www.recruitingbypaycor.com"):
            return None
        client = (parse_qs(parts.query).get("clientId") or [""])[0].lower()
        if not _ID.match(client):
            return None
        return SourceRef(
            platform=self.platform,
            identifier=client,
            url=f"{SITE}/CareerHome.action?clientId={client}",
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The careers home lists every open job on one page (93 on the largest seen)."""
        client = source.identifier.lower()
        if not _ID.match(client):
            raise IncompleteRun(f"'{client}' is not a Paycor client id")
        try:
            response = await ctx.get(f"{SITE}/CareerHome.action", params={"clientId": client})
        except FetchError as exc:
            if exc.status in (404, 410):
                raise SourceNotFound(f"no Paycor careers page '{client}'") from exc
            raise IncompleteRun(f"careers page failed: {exc}") from exc
        doc = Selector(text=response.text)
        if not doc.css("#gnewtonCareerBody, #gnewtonCareerHome, .gnewtonCareerGroupRowClass"):
            if "gnewton" not in response.text:
                raise SourceNotFound(f"no Paycor careers page '{client}'")
        seen: set[str] = set()
        for link in doc.xpath('//a[contains(@href, "JobIntroduction.action")]'):
            href = link.attrib.get("href", "")
            job_id = (parse_qs(urlsplit(href).query).get("id") or [""])[0]
            if not job_id or job_id in seen:
                continue
            seen.add(job_id)
            row = link.xpath("ancestor::tr[1]")
            cells = [
                " ".join(t.split()) for t in (row or link).xpath(".//text()").getall() if t.strip()
            ]
            yield RawJob(
                source=source,
                external_id=job_id,
                data={
                    "title": " ".join(link.xpath("string(.)").get("").split())
                    or (cells[0] if cells else ""),
                    "location": cells[1] if len(cells) > 1 else "",
                    "url": f"{SITE}/JobIntroduction.action?clientId={client}&id={job_id}&lang=en",
                },
            )

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        doc = Selector(text=(await ctx.get(raw.data["url"])).text)
        body = doc.css("#gnewtonJobDescriptionText")
        raw.detail = {
            "title": _cell(doc, "gnewtonJobPosition").removeprefix("Position:").strip(),
            "location": _cell(doc, "gnewtonJobLocationInfo"),
            "job_id": _cell(doc, "gnewtonJobID").removeprefix("Job Id:").strip(),
            "description": "".join(body.xpath("./node()").getall()).strip(),
            "company": " ".join(doc.xpath("string(//title)").get("").split()),
        }
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        locations = unique_locations(
            clean_location(p) for p in (detail.get("location"), job.get("location")) if p
        )
        url = canonical_url(job["url"])
        description_html = str(detail.get("description") or "")
        return JobRecord(
            external_id=raw.external_id,
            title=detail.get("title") or job.get("title") or "",
            # The pages don't name the employer reliably; it comes from the source row.
            company=raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=url,  # applications start on the job page
            remote=RemoteStatus.REMOTE if mentions_remote(*locations) else None,
            requisition_id=detail.get("job_id") or None,
        )
