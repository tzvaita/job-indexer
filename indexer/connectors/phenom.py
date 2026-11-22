"""Phenom career sites (on employers' own domains). See docs/connectors/phenom.md."""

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
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
_COUNTRY = re.compile(r"^[a-z]{2,6}$")  # "us", "ca", "global"
_LANG = re.compile(r"^[a-z]{2}$")
_CSRF = re.compile(r'"csrfToken"\s*:\s*"([^"]+)"')
_SITE_PATH = re.compile(r"^/([a-z]{2,6})/([a-z]{2})(?:/|$)")
_REF_NUM = re.compile(r'"refNum"\s*:\s*"([^"]+)"')
PAGE_SIZE = 100  # the most the search serves
# Past this many rows a page comes back empty although totalHits still counts every job.
RESULT_WINDOW = 9_900


def _parts(identifier: str) -> tuple[str, str, str]:
    """`host/country/lang` → (base URL, country, lang)."""
    pieces = identifier.split("/")
    if len(pieces) != 3 or not _HOST.match(pieces[0]):
        raise IncompleteRun(f"identifier must be host/country/lang, got '{identifier}'")
    host, country, lang = pieces
    if not _COUNTRY.match(country) or not _LANG.match(lang):
        raise IncompleteRun(f"identifier must be host/country/lang, got '{identifier}'")
    return f"https://{host}", country, lang


class PhenomConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "phenom"
    name: ClassVar[str] = "Phenom"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,
        "employment_type": True,  # the job's "type"
        "remote": False,  # only when the place says so
        "posted_at": True,  # postedDate
        "requisition_id": True,  # reqId
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description is on the job page

    def detect(self, url: str) -> SourceRef | None:
        """Phenom sites run on the employer's own domain, so a URL alone can't be told
        apart; sources are added as `host/country/lang` (`careers.king.com/us/en`)."""
        return None

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Read the search page for its CSRF token and site code, then page through
        `POST /widgets` (100 a page) until `totalHits` rows are served."""
        base, country, lang = _parts(source.identifier)
        try:
            page = await ctx.get(f"{base}/{country}/{lang}/search-results")
        except FetchError as exc:
            if exc.status in (404, 410):
                raise SourceNotFound(f"no Phenom site {source.identifier}") from exc
            raise IncompleteRun(f"search page failed: {exc}") from exc
        # The site may live under another path than the one given (Philips: /na/en for
        # /us/en); the search page's final address says where.
        landed = _SITE_PATH.match(urlsplit(str(page.url)).path)
        if landed:
            country, lang = landed.group(1), landed.group(2)
        csrf = _CSRF.search(page.text)
        if not csrf:
            if "phApp" not in page.text and "phenompeople" not in page.text:
                raise SourceNotFound(f"{base} is not a Phenom site (any more)")
            raise IncompleteRun("search page without its CSRF token")
        ref_num = _REF_NUM.search(page.text)
        locale = f"{lang}_{country}"
        seen: set[str] = set()
        rows, total, offset = 0, None, 0
        while total is None or offset < total:
            payload: dict[str, Any] = {
                "lang": locale,
                "deviceType": "desktop",
                "country": country,
                "pageName": "search-results",
                "ddoKey": "refineSearch",
                "sortBy": "",
                "subsearch": "",
                "from": offset,
                "jobs": True,
                "counts": True,
                "all_fields": ["category", "country", "state", "city"],
                "size": PAGE_SIZE,
                "clearAll": False,
                "jdsource": "facets",
                "isSliderEnable": False,
                "pageId": "page1",
                "siteType": "external",
                "keywords": "",
                "global": True,
                "selected_fields": {},
                "locationData": {},
            }
            if ref_num:
                payload["refNum"] = ref_num.group(1)
            try:
                body = await ctx.post_json(
                    f"{base}/widgets", payload, headers={"x-csrf-token": csrf.group(1)}
                )
            except FetchError as exc:
                raise IncompleteRun(f"search at {offset} failed: {exc}") from exc
            search = (body or {}).get("refineSearch") or {}
            jobs = (search.get("data") or {}).get("jobs")
            if not isinstance(jobs, list):
                raise IncompleteRun(f"search at {offset} had no jobs list")
            if total is None:
                total = int(search.get("totalHits") or 0)
                if total > RESULT_WINDOW:
                    raise IncompleteRun(f"{total} jobs is past the {RESULT_WINDOW}-row window")
            rows += len(jobs)
            for job in jobs:
                job_id = str(job.get("jobId") or job.get("reqId") or "")
                if not job_id:
                    raise IncompleteRun("job without jobId")
                if job_id not in seen:
                    seen.add(job_id)
                    yield RawJob(
                        source=source,
                        external_id=job_id,
                        data={**job, "_path": f"{country}/{lang}"},
                    )
            if not jobs:
                break
            offset += PAGE_SIZE
        if rows < (total or 0):
            raise IncompleteRun(f"served {rows} of {total} jobs")

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        base, country, lang = _parts(raw.source.identifier)
        path = raw.data.get("_path") or f"{country}/{lang}"
        response = await ctx.get(f"{base}/{path}/job/{raw.external_id}")
        found = jsonld.job_postings(response.text)
        detail = dict(found[0]) if found else {}
        if not str(detail.get("description") or "").strip():
            # Some pages (Cadila Pharma) carry no JobPosting; the page's own data block
            # (`phApp.ddo` → jobDetail) holds the same text.
            job = _page_job(response.text)
            detail["description"] = job.get("description") or ""
            if job.get("companyName") and not detail.get("hiringOrganization"):
                detail["hiringOrganization"] = {"name": job["companyName"]}
        raw.detail = detail
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        page = raw.detail or {}
        base, country, lang = _parts(raw.source.identifier)
        places = job.get("multi_location") or [job.get("location") or job.get("cityStateCountry")]
        places = [*places, *jsonld.locations(page)]
        locations = unique_locations(clean_location(str(p)) for p in places if p)
        url = f"{base}/{job.get('_path') or f'{country}/{lang}'}/job/{raw.external_id}"
        description_html = str(page.get("description") or "")
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("title") or page.get("title") or "").strip(),
            company=jsonld.company_name(page) or raw.source.company_name or base.split("//")[1],
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            # Some sites send applicants to their ATS (King: Workday); that link is kept.
            apply_url=canonical_url(str(job.get("applyUrl") or url)),
            employment_type=employment_type(str(job.get("type") or "")),
            remote=RemoteStatus.REMOTE if mentions_remote(*locations) else None,
            posted_at=jsonld.parse_date(job.get("postedDate"))
            or jsonld.parse_date(page.get("datePosted")),
            requisition_id=str(job.get("reqId") or "") or None,
        )


def _page_job(page: str) -> dict[str, Any]:
    """`phApp.ddo = {...}` → its jobDetail's job, or {}."""
    at = page.find("phApp.ddo")
    start = page.find("{", at) if at >= 0 else -1
    if start < 0:
        return {}
    try:
        ddo, _ = json.JSONDecoder().raw_decode(page[start:])
    except ValueError:
        return {}
    job = (
        (((ddo.get("jobDetail") or {}).get("data")) or {}).get("job")
        if isinstance(ddo, dict)
        else None
    )
    return job if isinstance(job, dict) else {}
