"""Taleo Business Edition career sites (*.tbe.taleo.net). See docs/connectors/taleo.md."""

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
    employment_type,
    html_to_text,
    mentions_remote,
    parse_salary_text,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

_INSTANCE = re.compile(r"^([a-z]{2,4})\d+$")  # phe01, phh02, tre01, lde02
_RID = re.compile(r"[?&]rid=(\d+)")
_NEXT = re.compile(r"searchResults\?next[^\"']*?rowFrom=(\d+)")
MAX_PAGES = 300
# Sidebar labels, matched by keyword; a label matching "type" is never a place.
_PLACE = re.compile(r"locat|locali[sz]ation|\bstate\b|\bcity\b|campus", re.I)
_ARRANGEMENT = re.compile(r"location type|work (arrangement|location type)|remote", re.I)
_PAY = re.compile(r"\bpay\b|salary|wage|compensation|hourly rate", re.I)
_REQ = re.compile(r"\breq\b|requisition|job id", re.I)
_KIND = re.compile(r"employment (type|status)|classification|worker category|job type", re.I)


def _labelled(fields: dict[str, str], pattern: re.Pattern[str]) -> list[str]:
    """Labels matching `pattern`, a plain "Location" first; place labels exclude types."""
    labels = [k for k in fields if pattern.search(k)]
    if pattern is _PLACE:
        labels = [k for k in labels if "type" not in k.lower()]
    return sorted(
        labels, key=lambda k: (k.lower() != "location", k.lower() != "primary location", k)
    )


def _parts(identifier: str) -> tuple[str, str, str, str]:
    """`instance/org/cws` → (base URL, instance, org, cws)."""
    pieces = identifier.split("/")
    shard = _INSTANCE.match(pieces[0]) if len(pieces) == 3 else None
    if not shard:
        raise IncompleteRun(f"identifier must be instance/org/cws, got '{identifier}'")
    instance, org, cws = pieces
    return f"https://{shard.group(1)}.tbe.taleo.net/{instance}/ats/careers/v2", instance, org, cws


class TaleoConnector(HtmlTemplateConnector):
    platform: ClassVar[str] = "taleo"
    name: ClassVar[str] = "Taleo"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # a pay field, on sites that have one
        "employment_type": True,  # a classification field, on sites that have one
        "remote": False,  # only when the location says so
        "posted_at": False,  # neither the list nor the job page shows a date
        "requisition_id": True,  # the requisition id (rid)
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description and location are on the job page

    def detect(self, url: str) -> SourceRef | None:
        """A search-results or job URL; the identifier is `instance/org/cws` (lower-case)."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        if not host.endswith(".tbe.taleo.net"):
            return None
        segments = [s for s in parts.path.split("/") if s]
        query = {k.lower(): v[0] for k, v in parse_qs(parts.query).items()}
        if not segments or not _INSTANCE.match(segments[0].lower()):
            return None
        org, cws = query.get("org"), query.get("cws")
        if not org or not cws or not cws.isdigit():
            return None
        identifier = f"{segments[0].lower()}/{org.lower()}/{cws}"
        base, *_ = _parts(identifier)
        return SourceRef(
            platform=self.platform,
            identifier=identifier,
            url=f"{base}/searchResults?org={org.upper()}&cws={cws}",
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Ten rows a page. A page with more to come links to the next offset
        (`rowFrom`); that link needs a session, but the same offset is served without one."""
        base, _, org, cws = _parts(source.identifier)
        seen: set[str] = set()
        row_from: int | None = 0
        pages = 0
        while row_from is not None and pages < MAX_PAGES:
            params = {"org": org.upper(), "cws": cws}
            if row_from:
                params["rowFrom"] = row_from
            try:
                response = await ctx.get(f"{base}/searchResults", params=params)
            except FetchError as exc:
                raise IncompleteRun(f"search page at row {row_from} failed: {exc}") from exc
            if not urlsplit(str(response.url)).path.endswith("/searchResults"):
                raise SourceNotFound(f"no Taleo career site '{source.identifier}'")
            page = Selector(text=response.text)
            links = page.css("a.viewJobLink")
            if not links and row_from:
                raise IncompleteRun(f"page at row {row_from} had no jobs although one was linked")
            for link in links:
                match = _RID.search(link.attrib.get("href", ""))
                if not match or match.group(1) in seen:
                    continue
                seen.add(match.group(1))
                yield RawJob(
                    source=source,
                    external_id=match.group(1),
                    data={
                        "title": " ".join(link.xpath("string(.)").get("").split()),
                        "url": link.attrib.get("href", ""),
                    },
                )
            following = [int(n) for n in _NEXT.findall(response.text)]
            row_from = max(following) if following and max(following) > (row_from or 0) else None
            pages += 1

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        base, _, org, cws = _parts(raw.source.identifier)
        response = await ctx.get(
            f"{base}/viewRequisition",
            params={"org": org.upper(), "cws": cws, "rid": raw.external_id},
        )
        page = Selector(text=response.text)
        block = page.css('div[name="cwsJobDescription"]')
        if not block:
            # Older layout: the text sits unnamed in the main column, after a tracking-pixel
            # section; the longest block there is the description.
            blocks = page.css("div.col-md-8 > section .col-xs-12")
            block = max(blocks, key=lambda b: len(b.xpath("string(.)").get("")), default=block)
        fields = {}
        for item in page.css(".oracletaleocwsv2-job-description .row > div"):
            label = " ".join(item.css("span.small").xpath("string(.)").get("").split())
            value = " ".join(item.css("strong").xpath("string(.)").get("").split())
            if label and value:
                fields[label.rstrip("*").strip()] = value
        raw.detail = {
            "description": "".join(block.xpath("./node()[not(self::script)]").getall()).strip(),
            "fields": fields,
        }
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        fields = detail.get("fields") or {}
        # Employers name their own sidebar fields ("Location", "Localisation", "Home
        # Campus (Location)", "Pay Rates", "Classification"); they are read by keyword.
        places = [clean_location(fields[k]) for k in _labelled(fields, _PLACE)]
        locations = unique_locations(p for p in places if p)
        location = locations[0] if locations else ""
        pay = next((fields[k] for k in _labelled(fields, _PAY)), None)
        kind = next((fields[k] for k in _labelled(fields, _KIND)), None)
        requisition = next((fields[k] for k in _labelled(fields, _REQ)), None)
        arrangement = " ".join(fields[k] for k in _labelled(fields, _ARRANGEMENT))
        base, _, org, cws = _parts(raw.source.identifier)
        url = f"{base}/viewRequisition?org={org.upper()}&cws={cws}&rid={raw.external_id}"
        description_html = detail.get("description") or ""
        return JobRecord(
            external_id=raw.external_id,
            title=job.get("title") or "",
            # The pages don't name the company; it comes from the source row.
            company=raw.source.company_name or org.upper(),
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=location,
            locations=locations,
            source_url=url,
            apply_url=canonical_url(
                f"{base}/applyRequisition?org={org.upper()}&cws={cws}&rid={raw.external_id}"
            ),
            salary=parse_salary_text(pay),
            employment_type=employment_type(kind),
            remote=RemoteStatus.REMOTE if mentions_remote(*locations, arrangement) else None,
            # The employer's own number ("Req #", "Job ID") when shown, else Taleo's rid.
            requisition_id=requisition or raw.external_id,
        )
