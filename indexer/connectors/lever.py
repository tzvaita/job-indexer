"""Lever job sites. See docs/connectors/lever.md."""

from __future__ import annotations

import html
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, ClassVar
from urllib.parse import urlsplit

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

API = "https://api.lever.co/v0/postings"
PAGE_SIZE = 100
_SLUG = re.compile(r"^[A-Za-z0-9._-]+$")
_WORKPLACE = {
    "remote": RemoteStatus.REMOTE,
    "hybrid": RemoteStatus.HYBRID,
    "onsite": RemoteStatus.ONSITE,
}


class LeverConnector(PublicFeedConnector):
    platform: ClassVar[str] = "lever"
    name: ClassVar[str] = "Lever"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # when the employer fills salaryRange
        "employment_type": True,  # categories.commitment, employer-defined labels
        "remote": True,  # workplaceType
        "posted_at": True,  # createdAt
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = False  # the list response has every field

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        segments = [s for s in parts.path.split("/") if s]
        slug: str | None = None
        if host == "jobs.lever.co" and segments:
            slug = segments[0]
        elif host == "api.lever.co" and segments[:2] == ["v0", "postings"] and len(segments) > 2:
            slug = segments[2]
        if not slug or not _SLUG.match(slug):
            return None
        return SourceRef(
            platform=self.platform,
            identifier=slug.lower(),
            url=f"https://jobs.lever.co/{slug.lower()}",
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Page with skip/limit until a short page. Lever gives no total to check against."""
        url = f"{API}/{source.identifier}"
        skip = 0
        seen: set[str] = set()
        while True:
            try:
                page = await ctx.get_json(
                    url, params={"mode": "json", "skip": skip, "limit": PAGE_SIZE}
                )
            except FetchError as exc:
                if exc.status == 404 and skip == 0:
                    raise SourceNotFound(f"no Lever site '{source.identifier}'") from exc
                raise IncompleteRun(f"page at skip={skip} failed: {exc}") from exc
            if not isinstance(page, list):
                raise IncompleteRun(f"unexpected response shape at skip={skip}")
            for job in page:
                job_id = str(job.get("id") or "")
                if not job_id:
                    raise IncompleteRun(f"posting without id at skip={skip}")
                if job_id in seen:  # the list shifted between pages; keep the first copy
                    continue
                seen.add(job_id)
                yield RawJob(source=source, external_id=job_id, data=job)
            if len(page) < PAGE_SIZE:
                return
            skip += PAGE_SIZE

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        categories = job.get("categories") or {}
        description_html = _description_html(job)
        location = clean_location(categories.get("location"))
        locations = unique_locations([location, *(categories.get("allLocations") or [])])
        return JobRecord(
            external_id=raw.external_id,
            title=job.get("text") or "",
            # Lever's API has no company name; it comes from the source row.
            company=raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=location or (locations[0] if locations else ""),
            locations=locations,
            source_url=job.get("hostedUrl")
            or f"https://jobs.lever.co/{raw.source.identifier}/{raw.external_id}",
            apply_url=canonical_url(
                job.get("applyUrl")
                or f"https://jobs.lever.co/{raw.source.identifier}/{raw.external_id}/apply"
            ),
            salary=_salary(job),
            employment_type=employment_type(categories.get("commitment")),
            remote=_WORKPLACE.get((job.get("workplaceType") or "").lower()),
            posted_at=_from_millis(job.get("createdAt")),
        )


def _description_html(job: dict[str, Any]) -> str:
    """Lever splits the text: intro, titled lists ("What you'll do"), closing section."""
    parts = [job.get("description") or ""]
    for section in job.get("lists") or []:
        title = html.escape(section.get("text") or "")
        parts.append(f"<h3>{title}</h3><div>{section.get('content') or ''}</div>")
    parts.append(job.get("additional") or "")
    return "\n".join(p for p in parts if p.strip())


def _from_millis(value: Any) -> datetime | None:
    if not isinstance(value, int | float):
        return None
    return datetime.fromtimestamp(value / 1000, tz=UTC)


def _salary(job: dict[str, Any]) -> Salary | None:
    rng = job.get("salaryRange") or {}
    raw_text = (job.get("salaryDescriptionPlain") or "").strip() or None
    if rng.get("min") is None and rng.get("max") is None:
        return Salary(raw=raw_text) if raw_text else None
    interval = rng.get("interval") or ""
    summary = f"{rng.get('min')}–{rng.get('max')} {rng.get('currency') or ''} {interval}".strip()
    return Salary(
        min=Decimal(str(rng["min"])) if rng.get("min") is not None else None,
        max=Decimal(str(rng["max"])) if rng.get("max") is not None else None,
        currency=(rng.get("currency") or None),
        period=guess_period(interval),  # "per-year-salary", "per-hour-wage", ...
        raw=summary,
    )
