"""Rippling job boards. See docs/connectors/rippling.md."""

from __future__ import annotations

import html
import re
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any, ClassVar
from urllib.parse import quote, urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import (
    canonical_url,
    employment_type,
    guess_period,
    html_to_text,
    jsonld,
    mentions_remote,
    unique_locations,
)
from indexer.records import EmploymentType, JobRecord, RemoteStatus, Salary
from indexer.transport import FetchContext, FetchError

API = "https://api.rippling.com/platform/api/ats/v1/board"
SITE = "https://ats.rippling.com"
_LOCALE = re.compile(r"^[a-z]{2}(-[A-Za-z]{2})?$")
# employmentType.label codes. "TEMP" is labelled "Temporary / Intern"; the code is clearer.
_TYPES = {
    "SALARIED_FT": EmploymentType.FULL_TIME,
    "HOURLY_FT": EmploymentType.FULL_TIME,
    "SALARIED_PT": EmploymentType.PART_TIME,
    "HOURLY_PT": EmploymentType.PART_TIME,
    "TEMP": EmploymentType.TEMPORARY,
    "INTERN": EmploymentType.INTERNSHIP,
    "CONTRACTOR": EmploymentType.CONTRACT,
}


class RipplingConnector(PublicFeedConnector):
    platform: ClassVar[str] = "rippling"
    name: ClassVar[str] = "Rippling"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # payRangeDetails
        "employment_type": True,
        "remote": False,  # no field; inferred when a location says remote
        "posted_at": True,  # createdOn
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = True  # description, type, dates and pay are only in the per-job call

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        segments = [s for s in parts.path.split("/") if s]
        board: str | None = None
        if host == "ats.rippling.com" and segments:
            if _LOCALE.match(segments[0]) and len(segments) > 1:
                segments = segments[1:]  # /en-GB/{board}/jobs
            board = segments[0]
        elif host == "api.rippling.com" and segments[:5] == [
            "platform",
            "api",
            "ats",
            "v1",
            "board",
        ]:
            board = segments[5] if len(segments) > 5 else None
        if not board:
            return None
        board = board.lower()
        return SourceRef(
            platform=self.platform, identifier=board, url=f"{SITE}/{quote(board)}/jobs"
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """One request lists the board (no description). No paging, no total."""
        try:
            jobs = await ctx.get_json(f"{API}/{quote(source.identifier)}/jobs")
        except FetchError as exc:
            if exc.status == 404:
                raise SourceNotFound(f"no Rippling board '{source.identifier}'") from exc
            raise IncompleteRun(f"board request failed: {exc}") from exc
        if not isinstance(jobs, list):
            raise IncompleteRun("unexpected response shape: not a list")
        for job in jobs:
            job_id = str(job.get("uuid") or "")
            if not job_id:
                raise IncompleteRun("job without uuid")
            yield RawJob(source=source, external_id=job_id, data=job)

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        detail = await ctx.get_json(
            f"{API}/{quote(raw.source.identifier)}/jobs/{quote(raw.external_id)}"
        )
        # Keep what normalise uses; the application form definition is large.
        raw.detail = {
            k: detail.get(k)
            for k in ("description", "workLocations", "employmentType", "createdOn",
                      "payRangeDetails", "companyName", "url")
        }  # fmt: skip
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        description_html = _description_html(detail)
        work_location = (job.get("workLocation") or {}).get("label")
        locations = unique_locations([*(detail.get("workLocations") or []), work_location])
        url = (
            detail.get("url")
            or job.get("url")
            or f"{SITE}/{raw.source.identifier}/jobs/{raw.external_id}"
        )
        kind = detail.get("employmentType") or {}
        return JobRecord(
            external_id=raw.external_id,
            title=job.get("name") or "",
            company=detail.get("companyName") or raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(f"{url.rstrip('/')}/apply"),
            salary=_salary(detail.get("payRangeDetails") or []),
            employment_type=_TYPES.get(kind.get("label") or "") or employment_type(kind.get("id")),
            remote=RemoteStatus.REMOTE if mentions_remote(*locations) else None,
            posted_at=jsonld.parse_date(detail.get("createdOn")),
        )


def _description_html(detail: dict[str, Any]) -> str:
    """The role text, then the company text under an "About" heading."""
    description = detail.get("description") or {}
    if isinstance(description, str):
        return description
    role = (description.get("role") or "").strip()
    company = (description.get("company") or "").strip()
    parts = [role] if role and html_to_text(role) else []
    if company and html_to_text(company):
        name = html.escape(detail.get("companyName") or "the company")
        parts.append(f"<h3>About {name}</h3>\n{company}")
    return "\n".join(parts)


def _salary(ranges: list[dict[str, Any]]) -> Salary | None:
    """Pay ranges (often one per location) collapse when currency and frequency agree."""
    ranges = [r for r in ranges if r.get("rangeStart") is not None or r.get("rangeEnd") is not None]
    if not ranges:
        return None
    summary = "; ".join(
        f"{r.get('rangeStart')}–{r.get('rangeEnd')} {r.get('currency') or ''} per "
        f"{(r.get('frequency') or '').lower()}"
        + (f" ({r['location']})" if r.get("location") else "")
        for r in ranges
    )
    if (
        len({r.get("currency") for r in ranges}) > 1
        or len({r.get("frequency") for r in ranges}) > 1
    ):
        return Salary(raw=summary)
    starts = [r["rangeStart"] for r in ranges if r.get("rangeStart") is not None]
    ends = [r["rangeEnd"] for r in ranges if r.get("rangeEnd") is not None]
    currency = (ranges[0].get("currency") or "").upper() or None
    return Salary(
        min=Decimal(str(min(starts))) if starts else None,
        max=Decimal(str(max(ends))) if ends else None,
        currency=currency if currency and len(currency) == 3 else None,
        period=guess_period(ranges[0].get("frequency") or ""),
        raw=summary,
    )
