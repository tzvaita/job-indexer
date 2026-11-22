"""Hireology career sites ({company}.hireology.careers). See docs/connectors/hireology.md."""

from __future__ import annotations

import math
import re
from collections.abc import AsyncIterator
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    employment_type,
    html_to_text,
    jsonld,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus, Salary, SalaryPeriod
from indexer.transport import FetchContext, FetchError

API = "https://api.hireology.com/v2/public/careers/{slug}"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
PAGE_SIZE = 100
MAX_PAGES = 100
_PERIOD = {"year": SalaryPeriod.YEAR, "hour": SalaryPeriod.HOUR, "month": SalaryPeriod.MONTH,
           "week": SalaryPeriod.WEEK, "day": SalaryPeriod.DAY}  # fmt: skip


class HireologyConnector(PublicFeedConnector):
    platform: ClassVar[str] = "hireology"
    name: ClassVar[str] = "Hireology"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # compensation, when given
        "employment_type": True,  # employment_status
        "remote": True,  # remote / hybrid flags
        "posted_at": True,  # created_at
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = False  # the public API carries each job's description

    def detect(self, url: str) -> SourceRef | None:
        """`{company}.hireology.careers` or `careers.hireology.com/{company}`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        if host.endswith(".hireology.careers") and host.count(".") == 2:
            slug = host.split(".")[0]
        elif host == "careers.hireology.com":
            segments = [s for s in parts.path.split("/") if s]
            slug = segments[0].lower() if segments else ""
        else:
            return None
        if not _SLUG.match(slug):
            return None
        return SourceRef(
            platform=self.platform, identifier=slug, url=f"https://{slug}.hireology.careers/"
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """`api.hireology.com/v2/public/careers/{slug}`, paged until `count` are read."""
        slug = source.identifier.lower()
        seen: set[str] = set()
        rows = 0
        total: int | None = None
        page, pages = 1, 1
        while page <= min(pages, MAX_PAGES):
            try:
                body = await ctx.get_json(
                    API.format(slug=slug), params={"page": page, "page_size": PAGE_SIZE}
                )
            except FetchError as exc:
                if page == 1 and exc.status in (404, 410):
                    raise SourceNotFound(f"no Hireology careers site '{slug}'") from exc
                raise IncompleteRun(f"page {page} failed: {exc}") from exc
            jobs = (body or {}).get("data")
            if not isinstance(jobs, list):
                raise IncompleteRun(f"page {page} had no data")
            if total is None:
                total = int((body or {}).get("count") or 0)
                pages = max(1, math.ceil(total / PAGE_SIZE))
            rows += len(jobs)
            for job in jobs:
                job_id = str(job.get("id") or "")
                if not job_id:
                    raise IncompleteRun("job without id")
                if str(job.get("status") or "Open").lower() != "open":
                    continue
                if job_id not in seen:
                    seen.add(job_id)
                    yield RawJob(source=source, external_id=job_id, data=job)
            page += 1
        # `count` covers every row served, open or not; a short read means a page went missing.
        if rows < (total or 0):
            raise IncompleteRun(f"served {rows} of {total} jobs")

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        locations = unique_locations(_place(p) for p in job.get("locations") or [])
        remote = None
        if job.get("remote"):
            remote = RemoteStatus.REMOTE
        elif job.get("hybrid"):
            remote = RemoteStatus.HYBRID
        if not locations and remote == RemoteStatus.REMOTE:
            locations = ["Remote"]
        url = str(job.get("career_site_url") or "")
        url = (
            url
            or f"https://careers.hireology.com/{raw.source.identifier}/{raw.external_id}/description"
        )
        company = (job.get("organization") or {}).get("name")
        description_html = str(job.get("job_description") or "")
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("name") or "").strip(),
            company=company or raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),
            salary=_salary(job.get("compensation") or {}),
            employment_type=employment_type(str(job.get("employment_status") or "")),
            remote=remote,
            posted_at=jsonld.parse_date(job.get("created_at")),
        )


def _place(loc: Any) -> str:
    if not isinstance(loc, dict):
        return ""
    return clean_location(", ".join(str(loc[k]) for k in ("city", "state") if loc.get(k)))


def _salary(comp: dict[str, Any]) -> Salary | None:
    if comp.get("is_comp_range"):
        low, high = _amount(comp.get("comp_range_min")), _amount(comp.get("comp_range_max"))
    else:
        low = high = _amount(comp.get("comp_single_amount"))
    if low is None and high is None:
        return None
    period = _PERIOD.get(str(comp.get("comp_period") or "").lower())
    raw = f"{low or ''} - {high or ''} {comp.get('comp_period') or ''}".strip()
    return Salary(min=low or high, max=high or low, currency=None, period=period, raw=raw)


def _amount(value: Any) -> Decimal | None:
    try:
        amount = Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None
    return amount if amount else None
