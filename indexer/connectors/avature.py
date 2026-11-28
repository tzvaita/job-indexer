"""Avature career portals (templated HTML). See docs/connectors/avature.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import ClassVar
from urllib.parse import urlsplit

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.html_template import HtmlTemplateConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    employment_type,
    html_to_text,
    jsonld,
    mentions_remote,
    parse_salary_text,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
_PORTAL = re.compile(r"^[A-Za-z0-9_]+(/[A-Za-z0-9_]+)?$")  # "careers", "en_US/careers"
_LEGEND = re.compile(r"(\d[\d,]*)\s*-\s*(\d[\d,]*)\s+of\s+(\d[\d,]*)")
_JOB_ID = re.compile(r"/JobDetail/(?:[^/?#]+/)?(\d+)")
MAX_PAGES = 400
_PLACE_LABEL = re.compile(r"locat|city|region|municipio|ubicaci|standort|lieu", re.I)
# Labelled fields that are part of the advert itself ("Job Description", "Requirements").
_TEXT_LABEL = re.compile(
    r"description|requirement|responsibilit|qualification|about the|what you|who you"
    r"|benefits|we offer|qué te|cómo será|descripci",
    re.I,
)


def _base(identifier: str) -> str:
    """`host/portal` → `https://host/portal`."""
    host, _, portal = identifier.partition("/")
    if not _HOST.match(host) or not _PORTAL.match(portal):
        raise IncompleteRun(f"identifier must be host/portal, got '{identifier}'")
    return f"https://{host}/{portal}"


def _source_base(source: SourceRef) -> str:
    """The portal's base URL with its path in the original case.

    Identifiers are stored lower-case, but Avature portal paths aren't case-insensitive:
    `delta.avature.net/en_us/careers` answers 404 where `en_US` works (seen 2026-11-28;
    five seeded portals had failed as SourceNotFound since 2026-11-22). The source's URL
    keeps the case, so it is used when it names the same portal."""
    base = _base(source.identifier)
    if source.url:
        found = re.match(r"(https://[^/]+/[^?#]*?)/(?:SearchJobs|JobDetail)\b", source.url)
        if found and found.group(1).lower() == base.lower():
            return found.group(1)
    return base


class AvatureConnector(HtmlTemplateConnector):
    platform: ClassVar[str] = "avature"
    name: ClassVar[str] = "Avature"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,  # only where the employer adds a pay field
        "employment_type": False,  # an "Employment Type" field, on some portals
        "remote": False,  # a remote field or the place, on some portals
        "posted_at": False,  # a "Date" field, on some portals
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description is on the job page

    def detect(self, url: str) -> SourceRef | None:
        """`{company}.avature.net/{portal}/SearchJobs` or `/JobDetail/...`. Portals on the
        employer's own domain (careers.cbre.com) are added by host."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        if not host.endswith(".avature.net"):
            return None
        segments = [s for s in parts.path.split("/") if s]
        marker = next((i for i, s in enumerate(segments) if s in ("SearchJobs", "JobDetail")), None)
        if not marker or marker > 2:
            return None
        portal = "/".join(segments[:marker])
        if not _PORTAL.match(portal):
            return None
        identifier = f"{host}/{portal}"
        return SourceRef(
            platform=self.platform, identifier=identifier, url=f"{_base(identifier)}/SearchJobs"
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """`SearchJobs?jobOffset=N`, a fixed number a page (25 on the portals seen), until
        the legend's total ("1-25 of 133 results") is reached."""
        base = _source_base(source)
        seen: set[str] = set()
        offset, total = 0, None
        for _ in range(MAX_PAGES):
            try:
                response = await ctx.get(f"{base}/SearchJobs", params={"jobOffset": offset})
            except FetchError as exc:
                if offset == 0 and exc.status in (404, 410):
                    raise SourceNotFound(f"no Avature portal {source.identifier}") from exc
                raise IncompleteRun(f"list at {offset} failed: {exc}") from exc
            page = Selector(text=response.text)
            if offset == 0 and "/Login" in str(response.url):
                raise SourceNotFound(f"{source.identifier} leads to a login page, not a portal")
            # Templates put the "1-25 of 133 results" legend in one of two places.
            legend = _LEGEND.search(
                " ".join(
                    page.css(".list-controls__text__legend, .pagination__legend")
                    .xpath("string(.)")
                    .getall()
                )
            )
            links = page.xpath('//a[contains(@href, "/JobDetail/")]')
            if offset == 0 and not legend and not links:
                if page.css(".list-controls, .article--result"):
                    return  # the template with no jobs
                raise IncompleteRun("page doesn't use the Avature job list template")
            if legend:
                start, end, count = (int(n.replace(",", "")) for n in legend.groups())
                if total is None:
                    total = count
                if count != total or start != offset + 1:
                    raise IncompleteRun(f"list at {offset} said {start}-{end} of {count}")
            rows = 0
            for link in links:
                href = link.attrib.get("href", "")
                found = _JOB_ID.search(href)
                title = " ".join(link.xpath("string(.)").get("").split())
                if not found or not title:
                    continue  # share buttons and image links repeat the job link
                rows += 1
                job_id = found.group(1)
                if job_id not in seen:
                    seen.add(job_id)
                    data = {"title": title, "url": href}
                    if place := _card_place(link):
                        data["place"] = place
                    yield RawJob(source=source, external_id=job_id, data=data)
            if total is None or not rows:
                break  # no legend: a single page
            offset = end
            if offset >= total:
                break
        if total is not None and len(seen) < total:
            raise IncompleteRun(f"found {len(seen)} of {total} jobs")

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        response = await ctx.get(raw.data["url"])
        page = Selector(text=response.text)
        labelled: dict[str, str] = {}
        blocks: list[str] = []
        for field in page.css(".article__content__view__field"):
            label = " ".join(
                field.css(".article__content__view__field__label")
                .xpath("string(.)")
                .get("")
                .split()
            )
            value = field.css(".article__content__view__field__value")
            label = label.rstrip(":").strip()
            if label and not _TEXT_LABEL.search(label):
                labelled.setdefault(label, " ".join(value.xpath("string(.)").get("").split()))
            elif value:  # unlabelled text, or a labelled part of the advert
                html = "".join(value.xpath("./node()").getall()).strip()
                blocks.append(f"<h3>{label}</h3>{html}" if label and html else html)
        if not any(b for b in blocks):
            # The older layout keeps the advert in one block.
            older = page.css("div.jobDescription")
            blocks = ["".join(older.xpath("./node()").getall()).strip()] if older else []
        found = jsonld.job_postings(response.text)
        raw.detail = {
            "fields": labelled,
            "description": "\n".join(b for b in blocks if b),
            "jsonld": dict(found[0]) if found else {},
        }
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        fields = detail.get("fields") or {}
        structured = detail.get("jsonld") or {}

        def field(*names: str) -> str | None:
            for name in names:
                for label, value in fields.items():
                    if label.lower() == name and value:
                        return value
            return None

        # Portals word the place label their own way ("Location(s)", "Primary Location",
        # "City / Region", "All Locations"); any label naming a location counts.
        place = field("location", "locations", "work location", "job location")
        if not place and field("city"):  # some portals split it: City, State, Country (BMC)
            parts = [field("city"), field("state", "region", "province"), field("country")]
            place = ", ".join(p for p in parts if p)
        place = place or next(
            (
                v
                for k, v in fields.items()
                if v and _PLACE_LABEL.search(k) and "type" not in k.lower()
            ),
            None,
        )
        # Some templates (Delta's) show the place only on the list card.
        places = [*jsonld.locations(structured), place or job.get("place")]
        locations = unique_locations(clean_location(p) for p in places if p)
        remote_field = (
            field("remote/hybrid", "remote", "work type", "workplace type") or ""
        ).lower()
        remote = jsonld.remote_status(structured)
        if remote is None and (remote_field in ("yes", "remote") or mentions_remote(*locations)):
            remote = RemoteStatus.REMOTE
        description_html = str(structured.get("description") or detail.get("description") or "")
        pay = field("pay range", "salary", "salary range", "compensation")
        if not pay:  # some put "Pay Range" as a heading inside the text
            found = re.search(r"Pay Range\s*([^\n]{3,80})", html_to_text(description_html))
            pay = found.group(1) if found else None
        if pay and (period := field("pay type")):
            pay = f"{pay} {period}"
        url = canonical_url(str(job.get("url") or ""))
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("title") or structured.get("title") or "").strip(),
            company=jsonld.company_name(structured)
            or raw.source.company_name
            or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=url,  # applications start on the job page
            salary=jsonld.salary(structured) or parse_salary_text(pay),
            employment_type=jsonld.job_employment_type(structured)
            or employment_type(field("employment type", "job type", "schedule")),
            remote=remote,
            posted_at=jsonld.parse_date(structured.get("datePosted"))
            or _date(field("date", "date published", "posted date", "posting date")),
        )


def _card_place(link: Selector) -> str | None:
    """The place on a list card's subtitle line, next to the reference number (Delta's
    template: "United States, New York, New York." then "Ref #34503")."""
    card = link.xpath(
        'ancestor::*[contains(concat(" ", normalize-space(@class), " "), " list__item__text ")][1]'
    )
    for span in card.css(".list__item__text__subtitle span"):
        text = " ".join(span.xpath("string(.)").get("").split()).rstrip(".").strip()
        if text and not text.lower().startswith(("ref", "job id", "req")):
            return text
    return None


def _date(value: str | None) -> datetime | None:
    """'Monday, November 2, 2026'. Numeric dates are left alone: day and month order
    differs between portals."""
    if not value:
        return None
    for fmt in ("%A, %B %d, %Y", "%B %d, %Y", "%d %B %Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(value.strip(), fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None
