"""Paycom career portals (paycomonline.net). See docs/connectors/paycom.md."""

from __future__ import annotations

import json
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

PORTAL = "https://www.paycomonline.net/v4/ats/web.php/portal/{token}"
_TOKEN = re.compile(r"^[0-9a-f]{32}$")
_CONFIG = re.compile(r"var configsFromHost = (\{.*?\});\s*var Mountable", re.S)
_MISSING = re.compile(r"Job board does not exist", re.I)
PAGE_SIZE = 100
MAX_PAGES = 200
# A job posted or closed mid-read shifts the count or a row between pages; the whole
# list is read again, up to this many times in all.
LISTING_READS = 3


class PaycomConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "paycom"
    name: ClassVar[str] = "Paycom"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # salaryRange / baseSalary, when the employer gives one
        "employment_type": True,  # positionType / employmentType
        "remote": False,  # remoteType, rarely filled
        "posted_at": True,  # datePosted
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description comes from the job posting resource

    def __init__(self) -> None:
        # The anonymous session each portal hands out, per source, for this process.
        self._sessions: dict[str, tuple[str, dict[str, str]]] = {}

    def detect(self, url: str) -> SourceRef | None:
        """`www.paycomonline.net/v4/ats/web.php/portal/{token}/career-page`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        if not parts.netloc.lower().endswith("paycomonline.net"):
            return None
        segments = [s.lower() for s in parts.path.split("/") if s]
        if "portal" not in segments:
            return None
        at = segments.index("portal")
        token = segments[at + 1] if at + 1 < len(segments) else ""
        if not _TOKEN.match(token):
            return None
        return SourceRef(
            platform=self.platform,
            identifier=token,
            url=f"{PORTAL.format(token=token)}/career-page",
        )

    async def _session(self, source: SourceRef, ctx: FetchContext) -> tuple[str, dict[str, str]]:
        """The portal page's `configsFromHost`: a session token and the API host."""
        portal = f"{PORTAL.format(token=source.identifier)}/career-page"
        try:
            page = await ctx.get(portal)
        except FetchError as exc:
            if exc.status in (404, 410):
                raise SourceNotFound(f"no Paycom portal {source.identifier}") from exc
            raise IncompleteRun(f"portal page failed: {exc}") from exc
        if _MISSING.search(page.text) or "jobsNotExist" in str(page.url):
            raise SourceNotFound(f"Paycom portal {source.identifier} does not exist")
        found = _CONFIG.search(page.text)
        try:
            config = json.loads(found.group(1)) if found else {}
            library = json.loads(config.get("libConfig") or "{}")
        except ValueError as exc:
            raise IncompleteRun("portal page config is not JSON") from exc
        service = str(library.get("atsPortalMantleServiceUrl") or "").rstrip("/")
        token = config.get("sessionJWT")
        host = urlsplit(service).netloc.lower()
        if (
            not token
            or not service.startswith("https://")
            or not host.endswith(".paycomonline.net")
        ):
            raise IncompleteRun("portal page without a session or a Paycom API host")
        headers = {
            "Authorization": str(token),
            "Locale": str(library.get("locale") or "en-US"),
            "Portal-Host-Referrer": portal,
        }
        self._sessions[source.identifier] = (service, headers)
        return service, headers

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        service, headers = await self._session(source, ctx)
        for _ in range(LISTING_READS):
            jobs = await self._read(service, headers, ctx)
            if jobs is not None:
                break
        else:
            raise IncompleteRun(f"the list kept changing over {LISTING_READS} reads")
        for job_id, preview in jobs.items():
            yield RawJob(source=source, external_id=job_id, data=preview)

    async def _read(
        self, service: str, headers: dict[str, str], ctx: FetchContext
    ) -> dict[str, dict[str, Any]] | None:
        """Every preview, or None when the count changed or a row moved mid-read."""
        jobs: dict[str, dict[str, Any]] = {}
        rows, total = 0, None
        for page in range(MAX_PAGES):
            payload = {
                "skip": page * PAGE_SIZE,
                "take": PAGE_SIZE,
                "filtersForQuery": {
                    "distanceFrom": 0,
                    "workEnvironments": [],
                    "positionTypes": [],
                    "educationLevels": [],
                    "categories": [],
                    "travelTypes": [],
                    "shiftTypes": [],
                    "otherFilters": [],
                    "keywordSearchText": "",
                    "location": "",
                    "sortOption": "",
                },
            }
            try:
                body = await ctx.post_json(
                    f"{service}/api/ats/job-posting-previews/search", payload, headers=headers
                )
            except FetchError as exc:
                raise IncompleteRun(f"search page {page} failed: {exc}") from exc
            previews = (body or {}).get("jobPostingPreviews")
            if not isinstance(previews, list):
                raise IncompleteRun(f"search page {page} had no previews list")
            count = int((body or {}).get("jobPostingPreviewsCount") or 0)
            if total is None:
                total = count
            elif count != total:
                return None
            rows += len(previews)
            for preview in previews:
                job_id = str(preview.get("jobId") or "")
                if not job_id:
                    raise IncompleteRun("preview without jobId")
                if job_id in jobs:
                    return None  # a row moved between pages
                jobs[job_id] = preview
            if not previews or rows >= total:
                break
        return jobs if rows >= (total or 0) else None

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        session = self._sessions.get(raw.source.identifier)
        service, headers = session or await self._session(raw.source, ctx)
        body = await ctx.get_json(
            f"{service}/api/ats/job-postings/{raw.external_id}", headers=headers
        )
        posting = (body or {}).get("jobPosting") or {}
        try:
            google = json.loads(posting.get("googleJobJson") or "{}")
        except ValueError:
            google = {}
        raw.detail = {
            "description": posting.get("description"),
            "qualifications": posting.get("qualifications"),
            "qualifications_title": posting.get("qualificationsTitle"),
            "salary_range": posting.get("salaryRange"),
            "position_type": posting.get("positionType"),
            "google": google if isinstance(google, dict) else {},
        }
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        google = detail.get("google") or {}
        parts = [str(detail.get("description") or "")]
        if detail.get("qualifications"):
            title = detail.get("qualifications_title") or "Qualifications"
            parts.append(f"<h3>{title}</h3>{detail['qualifications']}")
        description_html = "\n".join(p for p in parts if p.strip())
        locations = unique_locations(jsonld.locations(google)) or unique_locations(
            [clean_location(str(job.get("locations") or ""))]
        )
        remote = RemoteStatus.REMOTE if mentions_remote(str(job.get("remoteType") or "")) else None
        if remote is None and mentions_remote(*locations):
            remote = RemoteStatus.REMOTE
        url = f"{PORTAL.format(token=raw.source.identifier)}/jobs/{raw.external_id}"
        kind = detail.get("position_type") or job.get("positionType")
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("jobTitle") or google.get("title") or "").strip(),
            company=jsonld.company_name(google) or raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),  # applications start on the job page
            salary=jsonld.salary(google) or parse_salary_text(detail.get("salary_range")),
            employment_type=employment_type(kind) or jsonld.job_employment_type(google),
            remote=remote,
            posted_at=jsonld.parse_date(google.get("datePosted")),
        )
