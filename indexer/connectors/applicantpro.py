"""ApplicantPro and iSolvedHire career sites (one engine, two hosts). See
docs/connectors/applicantpro.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import ClassVar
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

_SUB = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_DOMAIN_ID = re.compile(r'"domain_id"\s*:\s*"(\d+)"')
_DISABLED = re.compile(r"career site has been disabled", re.I)
_WORKPLACE = {
    "remote": RemoteStatus.REMOTE,
    "hybrid": RemoteStatus.HYBRID,
    "onsite": RemoteStatus.ONSITE,
}


class ApplicantProConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "applicantpro"
    name: ClassVar[str] = "ApplicantPro"
    kind = "ats"
    host_suffix: ClassVar[str] = "applicantpro.com"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # JSON-LD baseSalary / pay fields, when given
        "employment_type": True,  # employmentType
        "remote": True,  # workplaceType
        "posted_at": True,  # JSON-LD datePosted
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description is on the job page

    def _base(self, sub: str) -> str:
        if not _SUB.match(sub):
            raise IncompleteRun(f"'{sub}' is not a {self.name} subdomain")
        return f"https://{sub}.{self.host_suffix}"

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(f".{self.host_suffix}") or host.count(".") != 2:
            return None
        sub = host.split(".")[0]
        if not _SUB.match(sub) or sub in ("www", "admin", "help"):
            return None
        return SourceRef(platform=self.platform, identifier=sub, url=f"{self._base(sub)}/jobs")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The careers page names its site (`domain_id`); `/core/jobs/{domain_id}` lists every
        job as JSON, with `jobCount` to check against."""
        base = self._base(source.identifier.lower())
        try:
            page = await ctx.get(f"{base}/jobs")
        except FetchError as exc:
            if exc.status in (404, 410):
                raise SourceNotFound(f"no {self.name} site '{source.identifier}'") from exc
            raise IncompleteRun(f"careers page failed: {exc}") from exc
        if _DISABLED.search(page.text):
            raise SourceNotFound(f"{self.name} site '{source.identifier}' is disabled")
        found = _DOMAIN_ID.search(page.text)
        if not found:
            raise IncompleteRun("careers page without its domain_id")
        try:
            body = await ctx.get_json(
                f"{base}/core/jobs/{found.group(1)}", params={"getParams": "{}"}
            )
        except FetchError as exc:
            raise IncompleteRun(f"jobs list failed: {exc}") from exc
        data = (body or {}).get("data") or {}
        jobs = data.get("jobs")
        if not isinstance(jobs, list):
            raise IncompleteRun("jobs list without jobs")
        seen: set[str] = set()
        for job in jobs:
            job_id = str(job.get("id") or "")
            if not job_id:
                raise IncompleteRun("job without id")
            if job_id not in seen:
                seen.add(job_id)
                yield RawJob(source=source, external_id=job_id, data=job)
        count = int(data.get("jobCount") or 0)
        if len(seen) < count:
            raise IncompleteRun(f"found {len(seen)} of {count} jobs")

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        url = str(
            raw.data.get("jobUrl") or f"{self._base(raw.source.identifier)}/jobs/{raw.external_id}"
        )
        response = await ctx.get(url)
        found = jsonld.job_postings(response.text)
        raw.detail = dict(found[0]) if found else {}
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        posting = raw.detail or {}
        place = ", ".join(str(job[k]) for k in ("city", "abbreviation") if job.get(k))
        places = [*jsonld.locations(posting), place]
        locations = unique_locations(clean_location(p) for p in places if p)
        remote = _WORKPLACE.get(str(job.get("workplaceType") or "").lower())
        if remote is None and mentions_remote(*locations):
            remote = RemoteStatus.REMOTE
        url = str(
            job.get("jobUrl") or f"{self._base(raw.source.identifier)}/jobs/{raw.external_id}"
        )
        description_html = str(posting.get("description") or "")
        pay = " ".join(
            str(job[k]) for k in ("minSalary", "maxSalary", "payType") if job.get(k)
        ).strip()
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("title") or posting.get("title") or "").strip(),
            company=jsonld.company_name(posting)
            or raw.source.company_name
            or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),
            salary=jsonld.salary(posting)
            or (parse_salary_text(pay) if job.get("minSalary") else None),
            employment_type=employment_type(job.get("employmentType"))
            or jsonld.job_employment_type(posting),
            remote=remote,
            posted_at=jsonld.parse_date(posting.get("datePosted")),
        )


class IsolvedHireConnector(ApplicantProConnector):
    """isolved Talent Acquisition: the same engine on isolvedhire.com."""

    platform: ClassVar[str] = "isolvedhire"
    name: ClassVar[str] = "iSolvedHire"
    host_suffix: ClassVar[str] = "isolvedhire.com"
