"""Ashby job boards. See docs/connectors/ashby.md."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar
from urllib.parse import quote, unquote, urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    employment_type,
    guess_period,
    html_to_text,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus, Salary
from indexer.transport import FetchContext, FetchError

API = "https://api.ashbyhq.com/posting-api/job-board"
BOARD = "https://jobs.ashbyhq.com"
_WORKPLACE = {
    "remote": RemoteStatus.REMOTE,
    "hybrid": RemoteStatus.HYBRID,
    "onsite": RemoteStatus.ONSITE,
}


class AshbyConnector(PublicFeedConnector):
    platform: ClassVar[str] = "ashby"
    name: ClassVar[str] = "Ashby"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # when the employer shows compensation on the posting
        "employment_type": True,  # employmentType
        "remote": True,  # workplaceType, when set
        "posted_at": True,  # publishedAt
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = False  # one response holds every field

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        segments = [unquote(s) for s in parts.path.split("/") if s]
        board: str | None = None
        if host == "jobs.ashbyhq.com" and segments:
            board = segments[0]
        elif host == "api.ashbyhq.com" and segments[:2] == ["posting-api", "job-board"]:
            board = segments[2] if len(segments) > 2 else None
        if not board or not board.strip() or "/" in board:
            return None
        board = board.strip().lower()  # board names are case-insensitive
        return SourceRef(platform=self.platform, identifier=board, url=f"{BOARD}/{quote(board)}")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """One request returns the whole board. Ashby gives no total to check against."""
        url = f"{API}/{quote(source.identifier)}"
        try:
            body = await ctx.get_json(url, params={"includeCompensation": "true"})
        except FetchError as exc:
            if exc.status == 404:
                raise SourceNotFound(f"no Ashby board '{source.identifier}'") from exc
            raise IncompleteRun(f"job board request failed: {exc}") from exc
        jobs = body.get("jobs") if isinstance(body, dict) else None
        if not isinstance(jobs, list):
            raise IncompleteRun("unexpected response shape: no jobs list")
        for job in jobs:
            job_id = str(job.get("id") or "")
            if not job_id:
                raise IncompleteRun("job without id")
            if job.get("isListed") is False:  # hidden from the public board
                continue
            yield RawJob(source=source, external_id=job_id, data=job)

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        description_html = job.get("descriptionHtml") or ""
        location = clean_location(job.get("location"))
        locations = unique_locations(
            [location, *((s or {}).get("location") for s in job.get("secondaryLocations") or [])]
        )
        board = quote(raw.source.identifier)
        return JobRecord(
            external_id=raw.external_id,
            title=job.get("title") or "",
            # The posting API has no company name; it comes from the source row.
            company=raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=location or (locations[0] if locations else ""),
            locations=locations,
            source_url=job.get("jobUrl") or f"{BOARD}/{board}/{raw.external_id}",
            apply_url=canonical_url(
                job.get("applyUrl") or f"{BOARD}/{board}/{raw.external_id}/application"
            ),
            salary=_salary(job),
            employment_type=employment_type(job.get("employmentType")),
            remote=_WORKPLACE.get((job.get("workplaceType") or "").lower()),
            posted_at=_parse_time(job.get("publishedAt")),
        )


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _salary(job: dict[str, Any]) -> Salary | None:
    """Base salary across compensation tiers (often one per location).

    Several tiers in one currency and period collapse to the lowest minimum and the
    highest maximum. Mixed currencies or periods keep only the summary text. Equity,
    bonus and commission components are ignored.
    """
    if not job.get("shouldDisplayCompensationOnJobPostings"):
        return None
    comp = job.get("compensation") or {}
    summary = comp.get("scrapeableCompensationSalarySummary") or comp.get("compensationTierSummary")
    components = [
        c
        for tier in comp.get("compensationTiers") or []
        for c in tier.get("components") or []
        if c.get("compensationType") == "Salary"
        and (c.get("minValue") is not None or c.get("maxValue") is not None)
    ]
    if not components:
        return Salary(raw=summary) if summary else None
    currencies = {c.get("currencyCode") for c in components}
    intervals = {c.get("interval") for c in components}
    if len(currencies) > 1 or len(intervals) > 1:
        return Salary(raw=summary or "; ".join(str(c.get("summary") or "") for c in components))
    mins = [c["minValue"] for c in components if c.get("minValue") is not None]
    maxs = [c["maxValue"] for c in components if c.get("maxValue") is not None]
    [currency], [interval] = currencies, intervals
    return Salary(
        min=Decimal(str(min(mins))) if mins else None,
        max=Decimal(str(max(maxs))) if maxs else None,
        currency=currency or None,
        period=guess_period(interval),  # "1 YEAR", "1 MONTH", "1 HOUR"
        raw=summary,
    )
