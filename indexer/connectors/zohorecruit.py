"""Zoho Recruit career sites ({company}.zohorecruit.com). See docs/connectors/zohorecruit.md."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any, ClassVar
from urllib.parse import urlsplit

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.html_template import HtmlTemplateConnector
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

_COMPANY = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_HOST = re.compile(r"^([a-z0-9][a-z0-9-]*)\.zohorecruit\.(com|eu|in|com\.au|com\.cn|jp)$")
_NOT_A_PLACE = {"none", "outside of united states", "remote"}


def _base(identifier: str) -> str:
    """`company` (zohorecruit.com) or `company.zohorecruit.eu` → the site's base URL."""
    host = identifier if "." in identifier else f"{identifier}.zohorecruit.com"
    if not _HOST.match(host):
        raise IncompleteRun(f"'{identifier}' is not a Zoho Recruit site")
    return f"https://{host}"


class ZohoRecruitConnector(HtmlTemplateConnector):
    platform: ClassVar[str] = "zohorecruit"
    name: ClassVar[str] = "Zoho Recruit"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,  # a Salary field on some sites
        "employment_type": True,  # Job_Type
        "remote": True,  # Remote_Job
        "posted_at": True,  # Date_Opened
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    # The careers page embeds every job, but some sites leave its description out there;
    # those jobs' own pages carry it.
    has_detail = True

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        found = _HOST.match(host)
        if not found or found.group(1) in ("www", "help", "careers"):
            return None
        identifier = found.group(1) if found.group(2) == "com" else host
        return SourceRef(
            platform=self.platform, identifier=identifier, url=f"https://{host}/jobs/Careers"
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The careers page holds every published job as JSON in `<input id="jobs">`."""
        base = _base(source.identifier.lower())
        try:
            response = await ctx.get(f"{base}/jobs/Careers")
        except FetchError as exc:
            if exc.status in (404, 410):
                raise SourceNotFound(f"no Zoho Recruit site '{source.identifier}'") from exc
            raise IncompleteRun(f"careers page failed: {exc}") from exc
        if urlsplit(str(response.url)).netloc != urlsplit(base).netloc:
            raise SourceNotFound(f"Zoho Recruit site '{source.identifier}' redirects away")
        jobs = _embedded_jobs(response.text)
        if jobs is None:
            raise IncompleteRun("careers page without its jobs data")
        for job in jobs:
            job_id = str(job.get("id") or "")
            if not job_id:
                raise IncompleteRun("job without id")
            # The site shows a job that is published, or that the employer chose to keep
            # on the career site after its publish status changed (Keep_on_Career_Site).
            if job.get("Publish") is False and not job.get("Keep_on_Career_Site"):
                continue
            yield RawJob(source=source, external_id=job_id, data=job)

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        if str(raw.data.get("Job_Description") or "").strip():
            raw.detail = {}  # already in the list: no request
            return raw
        response = await ctx.get(self._job_url(raw))
        found = _embedded_jobs(response.text) or []
        mine = next((j for j in found if str(j.get("id")) == raw.external_id), None)
        raw.detail = {"Job_Description": (mine or {}).get("Job_Description")}
        return raw

    def _job_url(self, raw: RawJob) -> str:
        title = (raw.data.get("Posting_Title") or raw.data.get("Job_Opening_Name") or "").strip()
        slug = re.sub(r"[^A-Za-z0-9]", "-", title)
        return f"{_base(raw.source.identifier.lower())}/jobs/Careers/{raw.external_id}/{slug}"

    def normalise(self, raw: RawJob) -> JobRecord:
        job = {**raw.data, **{k: v for k, v in (raw.detail or {}).items() if v}}
        locations = unique_locations([_place(job)])
        remote = RemoteStatus.REMOTE if job.get("Remote_Job") is True else None
        if remote is None and (
            mentions_remote(*locations) or "remote" in str(job.get("City")).lower()
        ):
            remote = RemoteStatus.REMOTE
        if not locations and remote == RemoteStatus.REMOTE:
            locations = ["Remote"]
        title = (job.get("Posting_Title") or job.get("Job_Opening_Name") or "").strip()
        url = self._job_url(raw)
        description_html = str(job.get("Job_Description") or "")
        return JobRecord(
            external_id=raw.external_id,
            title=title,
            company=job.get("Client_Name") or raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),
            salary=parse_salary_text(str(job["Salary"])) if job.get("Salary") else None,
            employment_type=employment_type(job.get("Job_Type")),
            remote=remote,
            posted_at=jsonld.parse_date(job.get("Date_Opened")),
        )


def _place(job: dict[str, Any]) -> str:
    parts = []
    for key in ("City", "State", "Country"):
        value = str(job.get(key) or "").strip()
        if value and value.lower() not in _NOT_A_PLACE:
            parts.append(value)
    return clean_location(", ".join(parts))


_JSON_PARSE = re.compile(r"var jobs = JSON\.parse\('(.*?)'\);", re.S)
_JS_ESCAPE = re.compile(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|.)", re.S)


def _embedded_jobs(page: str) -> list[dict[str, Any]] | None:
    """The jobs a Zoho page embeds: `<input id="jobs" value="[...]">` on most careers
    pages, `var jobs = JSON.parse('...')` (a JavaScript string) on job pages and some
    careers pages. None when neither is there."""
    value = Selector(text=page).xpath('//input[@id="jobs"]/@value').get()
    if value is None:
        found = _JSON_PARSE.search(page)
        if not found:
            return None
        value = _JS_ESCAPE.sub(_unescape, found.group(1))
    try:
        jobs = json.loads(value)
    except ValueError as exc:
        raise IncompleteRun("jobs data is not JSON") from exc
    return jobs if isinstance(jobs, list) else None


def _unescape(match: re.Match[str]) -> str:
    code = match.group(1)
    if code[0] in "xu" and len(code) > 1:
        return chr(int(code[1:], 16))
    return code  # \- \/ \' \\ and the like: the character itself
