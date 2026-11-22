"""HireBridge career pages (recruit.hirebridge.com/v3/jobs/list.aspx?cid=). See
docs/connectors/hirebridge.md."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import ClassVar
from urllib.parse import parse_qs, urlencode, urlsplit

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

SITE = "https://recruit.hirebridge.com/v3/Jobs"
_FIELD = "ctl00_pageContent_ctl00_"
# The job page's labelled text blocks, in order, with their headings.
_SECTIONS = (
    ("jobdesc", None),
    ("skilldesc", "Skills & Requirements"),
    ("qualdesc", "Qualifications"),
)


def _text(doc: Selector, field: str) -> str:
    return " ".join(doc.css(f"#{_FIELD}{field}").xpath("string(.)").get("").split())


class HireBridgeConnector(HtmlTemplateConnector):
    platform: ClassVar[str] = "hirebridge"
    name: ClassVar[str] = "HireBridge"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,
        "employment_type": False,
        "remote": False,  # only when the place says so
        "posted_at": False,
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description is on the job page

    def detect(self, url: str) -> SourceRef | None:
        """`recruit.hirebridge.com/v3/jobs/list.aspx?cid={id}`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        if parts.netloc.lower() != "recruit.hirebridge.com":
            return None
        cid = {k.lower(): v[0] for k, v in parse_qs(parts.query).items()}.get("cid", "")
        if not cid.isdigit():
            return None
        return SourceRef(platform=self.platform, identifier=cid, url=f"{SITE}/list.aspx?cid={cid}")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The list page links every open job (`JobDetails.aspx?cid=&jid=`); no paging (198
        on the largest seen)."""
        cid = source.identifier
        if not cid.isdigit():
            raise IncompleteRun(f"'{cid}' is not a HireBridge company id")
        try:
            response = await ctx.get(f"{SITE}/list.aspx", params={"cid": cid})
        except FetchError as exc:
            if exc.status in (404, 410):
                raise SourceNotFound(f"no HireBridge list '{cid}'") from exc
            raise IncompleteRun(f"list page failed: {exc}") from exc
        doc = Selector(text=response.text)
        seen: set[str] = set()
        for link in doc.xpath('//a[contains(@href, "JobDetails.aspx")]'):
            query = parse_qs(urlsplit(link.attrib.get("href", "")).query)
            jid = (query.get("jid") or [""])[0]
            if not jid.isdigit() or jid in seen:
                continue
            seen.add(jid)
            row = link.xpath("ancestor::li[1]")
            department = (
                " ".join(row.css(".department").xpath("string(.)").get("").split()) if row else ""
            )
            params = {"cid": cid, "jid": jid, "bid": (query.get("bid") or ["1"])[0]}
            yield RawJob(
                source=source,
                external_id=jid,
                data={
                    "title": " ".join(link.xpath("string(.)").get("").split()),
                    "department": department,
                    "url": f"{SITE}/JobDetails.aspx?{urlencode(params)}",
                },
            )
        if not seen and not doc.css("#ctl00_pageContent_ctl00_ctl00_RepeaterListing, form"):
            raise IncompleteRun("list page without the listing")

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        doc = Selector(text=(await ctx.get(raw.data["url"])).text)
        parts = []
        for field, heading in _SECTIONS:
            block = doc.css(f"#{_FIELD}{field}")
            html = "".join(block.xpath("./node()").getall()).strip()
            if html and html_to_text(html).strip():
                parts.append(f"<h3>{heading}</h3>{html}" if heading else html)
        raw.detail = {
            "title": _text(doc, "jobtitle"),
            "location": _text(doc, "jobloc"),
            "description": "\n".join(parts),
        }
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        place = detail.get("location") or ""
        locations = unique_locations([clean_location(place)]) if place else []
        url = canonical_url(job["url"])
        description_html = str(detail.get("description") or "")
        return JobRecord(
            external_id=raw.external_id,
            title=detail.get("title") or job.get("title") or "",
            # The pages don't name the employer; it comes from the source row.
            company=raw.source.company_name or f"HireBridge {raw.source.identifier}",
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=url,  # applications start on the job page
            remote=RemoteStatus.REMOTE if mentions_remote(*locations) else None,
        )
