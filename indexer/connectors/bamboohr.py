"""BambooHR career sites. See docs/connectors/bamboohr.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any, ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.hidden_json import HiddenJsonConnector
from indexer.normalise import (
    canonical_url,
    employment_type,
    html_to_text,
    jsonld,
    parse_salary_text,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

_SUBDOMAIN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
# locationType, inferred from live data (2026-11-21): type 1 jobs have no office
# address, only a region; types 0 and 2 have one.
_LOCATION_TYPE = {"0": RemoteStatus.ONSITE, "1": RemoteStatus.REMOTE, "2": RemoteStatus.HYBRID}


def _base(company: str) -> str:
    return f"https://{company}.bamboohr.com"


class BambooHRConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "bamboohr"
    name: ClassVar[str] = "BambooHR"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # compensation text, parsed
        "employment_type": True,  # employmentStatusLabel
        "remote": True,  # locationType
        "posted_at": True,  # datePosted (detail)
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = True  # description, date, pay and country are in the per-job call

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(".bamboohr.com") or host.count(".") != 2:
            return None
        company = host.split(".")[0]
        if company in {"www", "api", "app", "help", "partners"} or not _SUBDOMAIN.match(company):
            return None
        return SourceRef(
            platform=self.platform, identifier=company, url=f"{_base(company)}/careers"
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The careers page's own JSON: every open job, no description. No paging."""
        try:
            response = await ctx.get(f"{_base(source.identifier)}/careers/list")
        except FetchError as exc:
            if exc.status in (401, 403):  # the company has made its careers page private
                raise SourceNotFound(f"BambooHR site '{source.identifier}' is not public") from exc
            raise IncompleteRun(f"job list failed: {exc}") from exc
        if urlsplit(str(response.url)).netloc.lower() != f"{source.identifier}.bamboohr.com":
            # Unknown companies redirect to www.bamboohr.com.
            raise SourceNotFound(f"no BambooHR site '{source.identifier}'")
        try:
            body = response.json()
        except ValueError as exc:
            raise IncompleteRun("job list is not JSON") from exc
        jobs = body.get("result") if isinstance(body, dict) else None
        if not isinstance(jobs, list):
            raise IncompleteRun("unexpected response shape: no result list")
        for job in jobs:
            job_id = str(job.get("id") or "")
            if not job_id:
                raise IncompleteRun("job without id")
            yield RawJob(source=source, external_id=job_id, data=job)

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        body = await ctx.get_json(
            f"{_base(raw.source.identifier)}/careers/{raw.external_id}/detail"
        )
        opening = ((body or {}).get("result") or {}).get("jobOpening") or {}
        keep = ("description", "datePosted", "compensation", "location", "atsLocation",
                "jobOpeningShareUrl", "employmentStatusLabel", "jobOpeningStatus")  # fmt: skip
        raw.detail = {k: opening.get(k) for k in keep}
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        description_html = detail.get("description") or ""
        remote = _LOCATION_TYPE.get(str(job.get("locationType")))
        if job.get("isRemote") is True:
            remote = RemoteStatus.REMOTE
        office = _place(detail.get("location") or job.get("location") or {})
        region = _place(detail.get("atsLocation") or job.get("atsLocation") or {})
        places = [office, region]
        if remote is RemoteStatus.REMOTE and not office:
            places = [f"Remote ({region})" if region else "Remote"]
        locations = unique_locations(places)
        url = detail.get("jobOpeningShareUrl") or (
            f"{_base(raw.source.identifier)}/careers/{raw.external_id}"
        )
        country = ((detail.get("location") or {}).get("addressCountry") or "").lower()
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("jobOpeningName") or "").strip(),
            # The careers API has no company name; it comes from the source row.
            company=raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),  # the form is on the job page
            salary=parse_salary_text(
                detail.get("compensation"),
                dollar_currency="USD" if country in ("united states", "usa") else None,
            ),
            employment_type=employment_type(
                detail.get("employmentStatusLabel") or job.get("employmentStatusLabel")
            ),
            remote=remote,
            posted_at=jsonld.parse_date(detail.get("datePosted")),
        )


def _place(loc: dict[str, Any]) -> str:
    country = loc.get("addressCountry") or loc.get("country")
    region = loc.get("state") or loc.get("province")
    return ", ".join(p for p in (loc.get("city"), region, country) if p)
