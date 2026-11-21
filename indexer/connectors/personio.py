"""Personio career pages. See docs/connectors/personio.md.

Two ways in, chosen per run:
- the XML feed (`/xml`): every position with its description in one request;
- when a company has switched the feed off (404): `search.json` for the list, plus the
  job page's JSON-LD for each new or changed position's description.
"""

from __future__ import annotations

import html
import re
from collections.abc import AsyncIterator
from typing import Any, ClassVar
from urllib.parse import urlsplit

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import (
    canonical_url,
    employment_type,
    html_to_text,
    jsonld,
    mentions_remote,
    unique_locations,
)
from indexer.records import EmploymentType, JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

_HOST = re.compile(r"^([a-z0-9][a-z0-9-]*)\.jobs\.personio\.(com|de)$")
XML_FIELDS = (
    "id", "subcompany", "office", "department", "recruitingCategory", "name",
    "employmentType", "seniority", "schedule", "keywords", "createdAt",
)  # fmt: skip


def _host(source: SourceRef) -> str:
    """The company's own host: `.com` unless its URL says `.de`."""
    if source.url:
        host = urlsplit(source.url).netloc.lower()
        if _HOST.match(host):
            return host
    return f"{source.identifier}.jobs.personio.com"


class PersonioConnector(PublicFeedConnector):
    platform: ClassVar[str] = "personio"
    name: ClassVar[str] = "Personio"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,
        "employment_type": True,  # employmentType + schedule
        "remote": False,  # no field; inferred when the office name says remote
        "posted_at": True,  # createdAt (feed) or datePosted (page)
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = True  # only used when the XML feed is off

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        match = _HOST.match(host)
        if not match or match.group(1) in {"www", "api"}:
            return None
        return SourceRef(platform=self.platform, identifier=match.group(1), url=f"https://{host}")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        base = f"https://{_host(source)}"
        # The feed without `language` gives each description in the company's default
        # language, and an empty one where a position exists only in another language.
        # Empty ones are filled from the English feed, then from the job page.
        try:
            response = await ctx.get(f"{base}/xml")
        except FetchError as exc:
            if exc.status != 404:
                raise IncompleteRun(f"XML feed failed: {exc}") from exc
            response = None  # feed switched off (or no such company): try search.json
        if response is not None:
            jobs = _from_xml(source, response.text)
            if any(not j.data["description_html"] for j in jobs):
                try:
                    english = await ctx.get(f"{base}/xml", params={"language": "en"})
                except FetchError as exc:
                    raise IncompleteRun(f"English XML feed failed: {exc}") from exc
                by_id = {j.external_id: j.data for j in _from_xml(source, english.text)}
                for job in jobs:
                    if not job.data["description_html"]:
                        job.data["description_html"] = (
                            by_id.get(job.external_id, {}).get("description_html") or ""
                        )
                        job.data["needs_page"] = not job.data["description_html"]
            for raw in jobs:
                yield raw
            return
        try:
            listing = await ctx.get_json(f"{base}/search.json")
        except FetchError as exc:
            if exc.status == 404:
                raise SourceNotFound(f"no Personio site '{source.identifier}'") from exc
            raise IncompleteRun(f"search.json failed: {exc}") from exc
        if not isinstance(listing, list):
            raise IncompleteRun("unexpected search.json shape")
        for job in listing:
            job_id = str(job.get("id") or "")
            if not job_id:
                raise IncompleteRun("position without id")
            yield RawJob(source=source, external_id=job_id, data={**job, "via": "search"})

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        if raw.data.get("via") != "search" and not raw.data.get("needs_page"):
            raw.detail = {}  # the feed carried everything; stored, so it isn't asked again
            return raw
        url = f"https://{_host(raw.source)}/job/{raw.external_id}"
        response = await ctx.get(url)
        postings = jsonld.job_postings(response.text)
        detail = dict(postings[0]) if postings else {}
        if not str(detail.get("description") or "").strip():
            # Some pages carry no JSON-LD: read the description blocks themselves.
            detail["description"] = _page_description(response.text)
        raw.detail = detail
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        page = raw.detail or {}
        from_feed = job.get("via") == "feed"
        job_url = f"https://{_host(raw.source)}/job/{raw.external_id}"
        if from_feed:
            description_html = job.get("description_html") or str(page.get("description") or "")
            places = [job.get("office"), *(job.get("additional_offices") or [])]
            posted_at = jsonld.parse_date(job.get("createdAt"))
            kind = _employment(job.get("employmentType"), job.get("schedule"))
        else:
            description_html = str(page.get("description") or "")
            places = job.get("offices") or [job.get("office")]
            if not any(places):  # the page's JSON-LD repeats the office; use it only if needed
                places = jsonld.locations(page)
            posted_at = jsonld.parse_date(page.get("datePosted"))
            kind = jsonld.job_employment_type(page) or _employment(
                job.get("employment_type"), job.get("schedule")
            )
        locations = unique_locations(places)
        company = (
            job.get("subcompany")
            or (jsonld.company_name(page) if page else "")
            or raw.source.company_name
            or raw.source.identifier
        )
        return JobRecord(
            external_id=raw.external_id,
            title=job.get("name") or "",
            company=company,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=job_url,
            apply_url=canonical_url(job_url),  # the application form is on the job page
            employment_type=kind,
            remote=RemoteStatus.REMOTE if mentions_remote(*locations) else None,
            posted_at=posted_at,
        )


def _from_xml(source: SourceRef, text: str) -> list[RawJob]:
    root = Selector(text=text, type="xml")
    if not root.xpath("/workzag-jobs"):
        raise IncompleteRun("XML feed without <workzag-jobs> root")
    jobs = []
    for pos in root.xpath("/workzag-jobs/position"):
        data: dict[str, Any] = {"via": "feed"}
        for name in XML_FIELDS:
            value = pos.xpath(f"normalize-space({name})").get()
            if value:
                data[name] = value
        data["additional_offices"] = [
            o.strip() for o in pos.xpath("additionalOffices/office/text()").getall() if o.strip()
        ]
        sections = []
        for section in pos.xpath("jobDescriptions/jobDescription"):
            heading = section.xpath("normalize-space(name)").get() or ""
            body = (section.xpath("string(value)").get() or "").strip()
            if body:
                sections.append(f"<h3>{html.escape(heading)}</h3>\n{body}" if heading else body)
        data["description_html"] = "\n".join(sections)
        if not data.get("id"):
            raise IncompleteRun("position without id")
        jobs.append(RawJob(source=source, external_id=data["id"], data=data))
    return jobs


def _page_description(markup: str) -> str:
    """Description items on a job page: an <h2> heading and a rich-text block each.

    Matched by the unhashed class names (`jb-description-item`, `rich-text-content`); the
    hashed ones (`page_jobDescriptionItem__eMzRv`) change with Personio's builds.
    """
    page = Selector(text=markup)
    parts = []
    for item in page.xpath(
        '//div[contains(concat(" ", normalize-space(@class), " "), " jb-description-item ")]'
    ):
        heading = " ".join((item.xpath("string(./h2)").get() or "").split())
        body = item.xpath(
            './div[contains(concat(" ", normalize-space(@class), " "), " rich-text-content ")]'
        )
        inner = "".join(body.xpath("./node()").getall()).strip() if body else ""
        if inner:
            parts.append(f"<h3>{html.escape(heading)}</h3>\n{inner}" if heading else inner)
    return "\n".join(parts)


def _employment(kind: str | None, schedule: str | None) -> EmploymentType | None:
    """employmentType says intern/freelance/temporary/permanent; schedule says hours."""
    by_kind = employment_type(kind)
    if by_kind not in (None, EmploymentType.FULL_TIME, EmploymentType.OTHER):
        return by_kind
    sched = (schedule or "").lower()
    part = "part" in sched or "teilzeit" in sched
    full = "full" in sched or "voll" in sched
    if part and not full:
        return EmploymentType.PART_TIME
    if full and not part:
        return EmploymentType.FULL_TIME
    return by_kind  # both or neither: the schedule doesn't settle it
