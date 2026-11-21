"""Dayforce career sites. See docs/connectors/dayforce.md."""

from __future__ import annotations

import html
import re
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any, ClassVar
from urllib.parse import quote, urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import canonical_url, clean_location, html_to_text, jsonld, unique_locations
from indexer.records import JobRecord, RemoteStatus, Salary
from indexer.transport import FetchContext, FetchError

API = "https://www.dayforcehcm.com/api"  # redirects to the tenant's regional host
SITE = "https://jobs.dayforcehcm.com"
_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_LOCALE = re.compile(r"^[A-Za-z]{2}(-[A-Za-z]{2})?$")
# Hiring rates come without a currency; the job's country settles it for these.
_CURRENCY = {
    "US": "USD", "USA": "USD", "CA": "CAD", "CAN": "CAD", "GB": "GBP", "GBR": "GBP",
    "AU": "AUD", "AUS": "AUD", "NZ": "NZD", "NZL": "NZD", "IE": "EUR", "IRL": "EUR",
}  # fmt: skip
# Rows of one job can spell its country both ways ("US" and "USA").
_ISO3 = {"USA": "US", "CAN": "CA", "GBR": "GB", "AUS": "AU", "NZL": "NZ", "IRL": "IE"}


class DayforceConnector(PublicFeedConnector):
    platform: ClassVar[str] = "dayforce"
    name: ClassVar[str] = "Dayforce"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # MinHiringRate / MaxHiringRate (no period given)
        "employment_type": False,  # JobType is an undocumented number
        "remote": True,  # IsVirtualLocation (true only)
        "posted_at": True,  # DatePosted
        "requisition_id": True,  # ParentRequisitionCode
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = False

    def detect(self, url: str) -> SourceRef | None:
        """`jobs.dayforcehcm.com/[{locale}/]{tenant}/{board}`; identifier `tenant/board`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        if parts.netloc.lower() != "jobs.dayforcehcm.com":
            return None
        segments = [s for s in parts.path.split("/") if s]
        if segments and _LOCALE.match(segments[0]) and len(segments) > 2:
            segments = segments[1:]
        if len(segments) < 2 or not all(_SEGMENT.match(s) for s in segments[:2]):
            return None
        tenant, board = segments[0].lower(), segments[1].lower()
        return SourceRef(
            platform=self.platform, identifier=f"{tenant}/{board}", url=f"{SITE}/{tenant}/{board}"
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """One feed request. Rows repeat per location (and per language): merged by
        reference number. An unknown tenant answers `[]`, like an empty board."""
        tenant, _, board = source.identifier.partition("/")
        if not board:
            raise IncompleteRun(f"identifier must be tenant/board, got '{source.identifier}'")
        params = {"includeActivePostingOnly": "true", "internalJobBoardCode": board}
        try:
            rows = await ctx.get_json(f"{API}/{quote(tenant)}/V1/JobFeeds", params=params)
        except FetchError as exc:
            raise IncompleteRun(f"job feed failed: {exc}") from exc
        if not isinstance(rows, list):
            raise IncompleteRun("unexpected response shape: not a list")
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            ref = row.get("ReferenceNumber") if isinstance(row, dict) else None
            if ref in (None, ""):
                raise IncompleteRun("feed row without ReferenceNumber")
            grouped.setdefault(str(ref), []).append(row)
        for ref, variants in grouped.items():
            yield RawJob(source=source, external_id=ref, data=_merge(variants))

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        description_html = _paragraphs(job.get("Description") or "")
        locations = unique_locations(job.get("all_places") or [])
        remote = RemoteStatus.REMOTE if job.get("IsVirtualLocation") is True else None
        if not locations and remote:
            locations = ["Remote"]
        tenant, _, board = raw.source.identifier.partition("/")
        url = job.get("JobDetailsUrl") or f"{SITE}/en-US/{tenant}/{board}/jobs/{raw.external_id}"
        requisition = job.get("ParentRequisitionCode")
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("Title") or "").strip(),
            company=job.get("CompanyName")
            or job.get("ParentCompanyName")
            or raw.source.company_name
            or tenant,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(job.get("ApplyUrl") or f"{url}/apply"),
            salary=_salary(job),
            remote=remote,
            posted_at=jsonld.parse_date(job.get("DatePosted")),
            requisition_id=str(requisition) if requisition not in (None, "") else None,
        )


def _merge(variants: list[dict[str, Any]]) -> dict[str, Any]:
    """One job from its rows: an English row's fields, every row's place."""
    english = [v for v in variants if str(v.get("CultureCode") or "").lower().startswith("en")]
    chosen = english or variants
    places = []
    for v in chosen:
        country = str(v.get("Country") or "")
        country = _ISO3.get(country.upper(), country)
        parts = [str(v.get("City") or ""), str(v.get("State") or ""), country]
        places.append(clean_location(", ".join(p for p in parts if p)))
    return {**chosen[0], "all_places": [p for p in places if p]}


def _paragraphs(text: str) -> str:
    """The feed's description is plain text with blank-line paragraphs."""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text.strip()) if b.strip()]
    return "\n".join(f"<p>{html.escape(b).replace(chr(10), '<br>')}</p>" for b in blocks)


def _salary(job: dict[str, Any]) -> Salary | None:
    low, high = job.get("MinHiringRate"), job.get("MaxHiringRate")
    if low is None and high is None:
        return None
    currency = _CURRENCY.get(str(job.get("Country") or "").upper())
    shown = "–".join(f"{v:g}" for v in (low, high) if v is not None)
    return Salary(
        min=Decimal(str(low)) if low is not None else None,
        max=Decimal(str(high)) if high is not None else None,
        currency=currency,
        period=None,  # not stated; guessing from the size of the number would mislead
        raw=f"{shown} {currency or ''} (hiring rate)".replace("  ", " "),
    )
