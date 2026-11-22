"""Dover career pages (app.dover.com/jobs/{slug}). See docs/connectors/dover.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.hidden_json import HiddenJsonConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    employment_type,
    html_to_text,
    jsonld,
    mentions_remote,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus, Salary, SalaryPeriod
from indexer.transport import FetchContext, FetchError

SITE = "https://app.dover.com"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_WORKPLACE = {
    "REMOTE": RemoteStatus.REMOTE,
    "HYBRID": RemoteStatus.HYBRID,
    "ONSITE": RemoteStatus.ONSITE,
}
_PERIOD = {"YEARLY": SalaryPeriod.YEAR, "HOURLY": SalaryPeriod.HOUR, "MONTHLY": SalaryPeriod.MONTH}


class DoverConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "dover"
    name: ClassVar[str] = "Dover"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # compensation bounds, when the employer shares them
        "employment_type": True,  # compensation.employment_type
        "remote": True,  # workplace_type
        "posted_at": True,  # created
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description comes from the job's portal resource

    def detect(self, url: str) -> SourceRef | None:
        """`app.dover.com/jobs/{slug}` (or a job under it)."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        segments = [s for s in parts.path.split("/") if s]
        if parts.netloc.lower() != "app.dover.com" or len(segments) < 2 or segments[0] != "jobs":
            return None
        slug = segments[1].lower()
        if not _SLUG.match(slug):
            return None
        return SourceRef(platform=self.platform, identifier=slug, url=f"{SITE}/jobs/{slug}")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The careers page's company id from its slug, then its job groups (every
        published job, grouped by team)."""
        slug = source.identifier.lower()
        try:
            page = await ctx.get_json(f"{SITE}/api/v1/careers-page-slug/{slug}")
        except FetchError as exc:
            if exc.status in (404, 410):
                raise SourceNotFound(f"no Dover careers page '{slug}'") from exc
            raise IncompleteRun(f"careers page lookup failed: {exc}") from exc
        client_id = (page or {}).get("id")
        if not client_id:
            raise SourceNotFound(f"no Dover careers page '{slug}'")
        try:
            groups = await ctx.get_json(f"{SITE}/api/v1/job-groups/{client_id}/job-groups")
        except FetchError as exc:
            raise IncompleteRun(f"job groups failed: {exc}") from exc
        if not isinstance(groups, list):
            raise IncompleteRun("job groups is not a list")
        for group in groups:
            for job in group.get("jobs") or []:
                job_id = str(job.get("id") or "")
                if not job_id:
                    raise IncompleteRun("job without id")
                if not job.get("is_published", True) or job.get("is_sample"):
                    continue
                yield RawJob(
                    source=source,
                    external_id=job_id,
                    data={**job, "_company": page.get("name"), "_team": group.get("name")},
                )

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        body = await ctx.get_json(f"{SITE}/api/v1/inbound/application-portal-job/{raw.external_id}")
        keep = ("user_provided_description", "compensation", "created", "client_name", "locations")
        raw.detail = {k: (body or {}).get(k) for k in keep}
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        places = detail.get("locations") or job.get("locations") or []
        locations = unique_locations(_place(p) for p in places if isinstance(p, dict))
        remote = _WORKPLACE.get(str(job.get("workplace_type") or ""))
        if remote is None and mentions_remote(*locations):
            remote = RemoteStatus.REMOTE
        if not locations and remote == RemoteStatus.REMOTE:
            locations = ["Remote"]
        pay = detail.get("compensation") or {}
        url = f"{SITE}/jobs/{raw.source.identifier.lower()}/{raw.external_id}"
        description_html = str(detail.get("user_provided_description") or "")
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("title") or "").strip(),
            company=detail.get("client_name")
            or job.get("_company")
            or raw.source.company_name
            or "",
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),
            salary=_salary(pay),
            employment_type=employment_type(
                str(pay.get("employment_type") or "").replace("_", " ")
            ),
            remote=remote,
            posted_at=jsonld.parse_date(detail.get("created")),
        )


def _place(loc: dict[str, Any]) -> str:
    option = loc.get("location_option") or {}
    if loc.get("location_type") == "REMOTE" and not option.get("city"):
        return clean_location(str(option.get("display_name") or loc.get("name") or "Remote"))
    return clean_location(str(option.get("display_name") or loc.get("name") or ""))


def _salary(pay: dict[str, Any]) -> Salary | None:
    low, high = _amount(pay.get("lower_bound")), _amount(pay.get("upper_bound"))
    if low is None and high is None:
        return None
    currency = pay.get("currency_code") or None
    period = _PERIOD.get(str(pay.get("salary_range_type") or ""))
    raw = (
        f"{low or ''} - {high or ''} {currency or ''} {pay.get('salary_range_type') or ''}".strip()
    )
    return Salary(min=low or high, max=high or low, currency=currency, period=period, raw=raw)


def _amount(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "", 0) else None
    except InvalidOperation:
        return None
