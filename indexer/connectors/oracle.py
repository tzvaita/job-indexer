"""Oracle Recruiting Cloud career sites (*.oraclecloud.com). See docs/connectors/oracle.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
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
    parse_salary_text,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

API = "/hcmRestApi/resources/latest"
_HOST = re.compile(r"^[a-z0-9-]+\.fa(\.[a-z0-9-]+)+\.oraclecloud\.com$")
_SITE = re.compile(r"^[A-Za-z0-9_]+$")
_SITE_PATH = re.compile(r"/sites/([A-Za-z0-9_]+)")
PAGE_LIMIT = 200
# Past this many rows a page comes back empty although the total still counts every job.
RESULT_WINDOW = 10_000
_WORKPLACE = {
    "ORA_REMOTE": RemoteStatus.REMOTE,
    "ORA_FULL_TIME_REMOTE": RemoteStatus.REMOTE,
    "ORA_HYBRID": RemoteStatus.HYBRID,
    "ORA_ON_SITE": RemoteStatus.ONSITE,
    "ORA_ONSITE": RemoteStatus.ONSITE,
}
# Employer lists name some sites after their host ("Fa Eyip Saasfaprod1").
_GENERATED_NAME = re.compile(r"^fa[ -][a-z0-9]+[ -]saasfaprod\d*$", re.I)
_PAY_PROMPT = re.compile(r"salary|pay|wage|compensation", re.I)


def _parts(identifier: str) -> tuple[str, str]:
    host, _, site = identifier.partition("/")
    if not _HOST.match(host) or not _SITE.match(site or ""):
        raise IncompleteRun(f"identifier must be host/site, got '{identifier}'")
    # Site numbers are upper-case on Oracle's own links (CX_1001); stored ids may not be.
    return f"https://{host}", site.upper()


class OracleConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "oracle"
    name: ClassVar[str] = "Oracle Recruiting"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,  # only where the employer adds a pay field
        "employment_type": False,  # JobSchedule / WorkerType, often empty
        "remote": True,  # WorkplaceTypeCode, often empty
        "posted_at": True,  # PostedDate
        "requisition_id": True,  # Id (the requisition number)
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = True  # the description comes from the details resource

    def detect(self, url: str) -> SourceRef | None:
        """`{pod}.fa.{region}.oraclecloud.com/hcmUI/CandidateExperience/en/sites/{site}`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        if not _HOST.match(host):
            return None
        found = _SITE_PATH.search(parts.path)
        site = found.group(1) if found else "CX_1"
        return SourceRef(
            platform=self.platform,
            identifier=f"{host}/{site}",
            url=f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}",
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Requisition pages of 200 (`offset`); `TotalJobsCount` is the total, and the run
        fails unless every one is found."""
        base, site = _parts(source.identifier)
        seen: set[str] = set()
        total: int | None = None
        offset = 0
        while total is None or offset < total:
            finder = (
                f"findReqs;siteNumber={site},limit={PAGE_LIMIT},offset={offset},"
                "sortBy=POSTING_DATES_DESC"
            )
            params = {
                "onlyData": "true",
                "expand": "requisitionList.secondaryLocations",
                "finder": finder,
            }
            try:
                body = await ctx.get_json(f"{base}{API}/recruitingCEJobRequisitions", params=params)
            except FetchError as exc:
                if offset == 0 and exc.status in (400, 404):
                    raise SourceNotFound(f"no Oracle site {source.identifier}") from exc
                raise IncompleteRun(f"requisitions at {offset} failed: {exc}") from exc
            items = (body or {}).get("items") or []
            if not items:
                raise IncompleteRun(f"requisitions at {offset}: empty response")
            page = items[0]
            if total is None:
                total = int(page.get("TotalJobsCount") or 0)
                if total > RESULT_WINDOW:
                    raise IncompleteRun(f"{total} jobs is past the {RESULT_WINDOW}-row window")
            reqs = page.get("requisitionList") or []
            for req in reqs:
                job_id = str(req.get("Id") or "")
                if not job_id:
                    raise IncompleteRun("requisition without Id")
                if job_id not in seen:
                    seen.add(job_id)
                    yield RawJob(source=source, external_id=job_id, data=req)
            if not reqs:
                break
            offset += PAGE_LIMIT
        # Some sites count a job the API never serves (Edel: 1,089 counted, the same 1,088
        # under every sort). A lost page would be 200 short; a shortfall this small isn't.
        slack = max(1, (total or 0) // 1000)
        if len(seen) < (total or 0) - slack:
            raise IncompleteRun(f"found {len(seen)} of {total} jobs")

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        base, site = _parts(raw.source.identifier)
        body = await ctx.get_json(
            f"{base}{API}/recruitingCEJobRequisitionDetails",
            params={
                "onlyData": "true",
                "expand": "all",
                "finder": f'ById;Id="{raw.external_id}",siteNumber={site}',
            },
        )
        item = ((body or {}).get("items") or [{}])[0]
        keep = (
            "ExternalDescriptionStr",
            "ExternalResponsibilitiesStr",
            "ExternalQualificationsStr",
            "JobSchedule",
            "WorkerType",
            "JobType",
            "requisitionFlexFields",
            "workLocation",
        )
        raw.detail = {k: item.get(k) for k in keep}
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        base, site = _parts(raw.source.identifier)
        description_html = "\n".join(
            str(detail.get(k))
            for k in (
                "ExternalDescriptionStr",
                "ExternalResponsibilitiesStr",
                "ExternalQualificationsStr",
            )
            if detail.get(k)
        )
        places = [job.get("PrimaryLocation")]
        places += [
            loc.get("Name") for loc in job.get("secondaryLocations") or [] if isinstance(loc, dict)
        ]
        locations = unique_locations(clean_location(p) for p in places if p)
        remote = _WORKPLACE.get(str(job.get("WorkplaceTypeCode") or ""))
        if remote is None and mentions_remote(*locations):
            remote = RemoteStatus.REMOTE
        page = f"{base}/hcmUI/CandidateExperience/en/sites/{site}/job/{raw.external_id}"
        schedule = detail.get("JobSchedule") or job.get("JobSchedule") or detail.get("JobType")
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("Title") or "").strip(),
            company=_company(raw.source.company_name, job) or base.split("//")[1].split(".")[0],
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=page,
            apply_url=canonical_url(page),  # applications start on the job page
            salary=parse_salary_text(_pay(detail.get("requisitionFlexFields"))),
            employment_type=employment_type(schedule) or employment_type(detail.get("WorkerType")),
            remote=remote,
            posted_at=jsonld.parse_date(job.get("PostedDate")),
            requisition_id=raw.external_id,
        )


def _company(name: str | None, job: dict[str, Any]) -> str | None:
    if name and not _GENERATED_NAME.match(name.strip()):
        return name
    return job.get("LegalEmployer") or job.get("BusinessUnit") or name


def _pay(fields: Any) -> str | None:
    """A flex field whose prompt names pay, e.g.
    {'Prompt': 'Hourly Salary Range', 'Value': '22.64 - 31.70'}."""
    for field in fields or []:
        if isinstance(field, dict) and _PAY_PROMPT.search(str(field.get("Prompt") or "")):
            value = str(field.get("Value") or "").strip()
            if value:
                prompt = str(field.get("Prompt") or "")
                return f"{value} {'per hour' if 'hour' in prompt.lower() else ''}".strip()
    return None
