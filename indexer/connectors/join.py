"""JOIN.com company pages. See docs/connectors/join.md.

A run reads the company page for the numeric company id, lists jobs through the
GraphQL query join.com's own pages use, and reads each new or changed job's page for
its JSON-LD (description, employment type, salary).
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any, ClassVar
from urllib.parse import quote, urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.hidden_json import HiddenJsonConnector
from indexer.normalise import canonical_url, employment_type, html_to_text, jsonld
from indexer.records import EmploymentType, JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

SITE = "https://join.com"
GRAPHQL = f"{SITE}/candidate-api/graphql"
PAGE_SIZE = 100
_QUERY = """
query PublicJobsList($input: PublicJobsQueryInput!) {
  publicJobs(input: $input) {
    items {
      id idParam title createdAt workplaceType remoteType
      city { cityName countryName }
      employmentType { name }
    }
    pageInfo { pageCount rowCount }
  }
}
"""
# The company object embedded in the page, with its domain (the slug) so a placeholder
# page served for another tenant can be caught.
_COMPANY = re.compile(
    r'"company"\s*:\s*\{\s*"id"\s*:\s*"?(?P<id>\d+)"?\s*,\s*'
    r'"name"\s*:\s*"(?P<name>(?:[^"\\]|\\.)*)"\s*,\s*"domain"\s*:\s*"(?P<domain>[^"]+)"'
)
_WORKPLACE = {
    "REMOTE": RemoteStatus.REMOTE,
    "HYBRID": RemoteStatus.HYBRID,
    "ONSITE": RemoteStatus.ONSITE,
}


class JoinConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "join"
    name: ClassVar[str] = "JOIN.com"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # JSON-LD baseSalary, when published
        "employment_type": True,
        "remote": True,  # workplaceType
        "posted_at": True,  # createdAt
        "requisition_id": False,
    }
    # Everything is on join.com, reported to rate-limit per IP at about 2/s.
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        segments = [s for s in parts.path.split("/") if s]
        if parts.netloc.lower() not in {"join.com", "www.join.com"}:
            return None
        if len(segments) < 2 or segments[0] != "companies":
            return None
        slug = segments[1].lower()
        return SourceRef(
            platform=self.platform, identifier=slug, url=f"{SITE}/companies/{quote(slug)}"
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        company_id, company_name = await self._company(source, ctx)
        page, collected = 1, 0
        while True:
            payload = {
                "query": _QUERY,
                "variables": {
                    "input": {
                        "companyId": company_id,
                        "paginationPage": {"page": page, "pageSize": PAGE_SIZE},
                        # id breaks title ties, so pages keep a stable order
                        "sort": [
                            {"name": "title", "direction": "ASC"},
                            {"name": "id", "direction": "ASC"},
                        ],
                    }
                },
            }
            try:
                body = await ctx.post_json(GRAPHQL, payload, headers={"content-language": "en-us"})
            except FetchError as exc:
                raise IncompleteRun(f"job list page {page} failed: {exc}") from exc
            listing = ((body or {}).get("data") or {}).get("publicJobs")
            if not isinstance(listing, dict) or body.get("errors"):
                raise IncompleteRun(f"GraphQL error on page {page}: {body.get('errors')}")
            info = listing.get("pageInfo") or {}
            for item in listing.get("items") or []:
                if not item:  # stale entries in their search index come back as null
                    continue
                job_id = str(item.get("id") or "")
                if not job_id:
                    raise IncompleteRun(f"job without id on page {page}")
                collected += 1
                yield RawJob(
                    source=source, external_id=job_id, data={**item, "company": company_name}
                )
            if page >= (info.get("pageCount") or 0):
                break
            page += 1
        if collected < (info.get("rowCount") or 0):
            raise IncompleteRun(f"got {collected} jobs, the API reported {info.get('rowCount')}")

    async def _company(self, source: SourceRef, ctx: FetchContext) -> tuple[int, str]:
        try:
            response = await ctx.get(f"{SITE}/companies/{quote(source.identifier)}")
        except FetchError as exc:
            if exc.status in (404, 410):  # 410: "Resource deleted"
                raise SourceNotFound(f"no JOIN company '{source.identifier}'") from exc
            raise IncompleteRun(f"company page failed: {exc}") from exc
        match = _COMPANY.search(response.text)
        if not match:
            raise IncompleteRun("company page has no company id")
        if match.group("domain").lower() != source.identifier.lower():
            raise IncompleteRun(
                f"company page belongs to '{match.group('domain')}', not '{source.identifier}'"
            )
        try:
            name = json.loads(f'"{match.group("name")}"')  # a JSON string in the page data
        except ValueError:
            name = match.group("name")
        return int(match.group("id")), name

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        response = await ctx.get(_job_url(raw))
        found = jsonld.job_postings(response.text)
        page = found[0] if found else {}
        raw.detail = {
            k: page.get(k)
            for k in ("description", "employmentType", "baseSalary", "hiringOrganization")
            if page.get(k)
        }
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        description_html = str(detail.get("description") or "")
        city = job.get("city") or {}
        location = ", ".join(p for p in (city.get("cityName"), city.get("countryName")) if p)
        workplace = _WORKPLACE.get((job.get("workplaceType") or "").upper())
        if not location and workplace is RemoteStatus.REMOTE:
            location = "Remote"
        url = _job_url(raw)
        return JobRecord(
            external_id=raw.external_id,
            title=job.get("title") or "",
            company=jsonld.company_name(detail)
            or job.get("company")
            or raw.source.company_name
            or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=location,
            locations=[location] if location else [],
            source_url=url,
            apply_url=canonical_url(url),  # applications start on the job page
            salary=jsonld.salary(detail),
            employment_type=jsonld.job_employment_type(detail) or _list_type(job),
            remote=workplace,
            posted_at=jsonld.parse_date(job.get("createdAt")),
        )


def _job_url(raw: RawJob) -> str:
    job_path = raw.data.get("idParam") or raw.external_id
    return f"{SITE}/companies/{quote(raw.source.identifier)}/{job_path}"


def _list_type(job: dict[str, Any]) -> EmploymentType | None:
    """The list's own label: "Employee" says nothing about hours, so it is left unknown."""
    name = ((job.get("employmentType") or {}).get("name") or "").strip()
    if not name or name.lower() == "employee":
        return None
    return employment_type(name)
