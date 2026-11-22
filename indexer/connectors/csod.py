"""Cornerstone OnDemand (CSOD) career sites. See docs/connectors/csod.md."""

from __future__ import annotations

import html
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.hidden_json import HiddenJsonConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    html_to_text,
    mentions_remote,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_SITE_PATH = re.compile(r"/careersite/(\d+)")
# The careers page hands every visitor an anonymous token in its `csod.context` block.
_TOKEN = re.compile(r'"token"\s*:\s*"([^"]+)"')
_API_HOST = re.compile(r"(https://[a-z0-9-]+\.api\.csod\.com)")
_CULTURE = re.compile(r'"cultureID"\s*:\s*(\d+)\s*,\s*"cultureName"\s*:\s*"([^"]+)"')
_DATE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
PAGE_SIZE = 25
MAX_PAGES = 400
US_ENGLISH = (1, "en-US")
# Text the form fills in where the recruiter wrote nothing: "<<ENTER DISPLAY JOB TITLE>>",
# "<<INTERNAL JOB DESCRIPTION>>".
_UNFILLED = re.compile(r"^\s*<<[^<>]*>>\s*$")


class _TokenRefused(Exception):
    """The job search answered 401 to the careers page's token."""


def _parts(identifier: str) -> tuple[str, int]:
    slug, _, site = identifier.partition("/")
    if not _SLUG.match(slug) or not site.isdigit():
        raise IncompleteRun(f"identifier must be company/site, got '{identifier}'")
    return slug, int(site)


def _home(slug: str, site: int) -> str:
    return f"https://{slug}.csod.com/ux/ats/careersite/{site}/home"


class CsodConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "csod"
    name: ClassVar[str] = "Cornerstone OnDemand"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,
        "employment_type": False,
        "remote": False,  # only when the place says so
        "posted_at": True,  # postingEffectiveDate
        "requisition_id": True,  # requisitionId
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = False  # the search carries each advert's text

    def detect(self, url: str) -> SourceRef | None:
        """`{company}.csod.com/ux/ats/careersite/{site}/home?c={company}`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        if not host.endswith(".csod.com") or host.count(".") != 2:
            return None
        slug = host.split(".")[0]
        found = _SITE_PATH.search(parts.path)
        if not _SLUG.match(slug) or slug in {"www", "api"} or not found:
            return None
        site = int(found.group(1))
        return SourceRef(
            platform=self.platform,
            identifier=f"{slug}/{site}",
            url=f"{_home(slug, site)}?c={slug}",
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Read the careers page for the anonymous token, the regional API host and the
        site's culture, then page through the job search (25 a page). Adverts whose title
        or text is unfilled in the site's culture are read once more in US English."""
        slug, site = _parts(source.identifier)
        for attempt in (1, 2):
            session, culture_id, culture_name = await self._session(source, ctx)
            try:
                jobs = await self._search(session, ctx, culture_id, culture_name)
                if culture_id != US_ENGLISH[0] and any(_unfilled(j) for j in jobs.values()):
                    fallback = await self._search(session, ctx, *US_ENGLISH)
                    for job_id, job in jobs.items():
                        other = fallback.get(job_id) or {}
                        for key in ("displayJobTitle", "externalDescription"):
                            if _blank(job.get(key)) and not _blank(other.get(key)):
                                job[key] = other[key]
                break
            except _TokenRefused:
                # Seen once on McDonald's (5,348 adverts): a 401 mid-list. A fresh
                # token from the careers page reads the list again, once.
                if attempt == 2:
                    raise IncompleteRun("the search refused two fresh tokens") from None
        for job_id, job in jobs.items():
            yield RawJob(
                source=source,
                external_id=job_id,
                data={**job, "_culture": culture_name, "_slug": slug, "_site": site},
            )

    async def _session(
        self, source: SourceRef, ctx: FetchContext
    ) -> tuple[tuple[str, str, int], int, str]:
        """The careers page's anonymous token, regional API host and culture."""
        slug, site = _parts(source.identifier)
        try:
            page = await ctx.get(_home(slug, site), params={"c": slug})
        except FetchError as exc:
            if exc.status == 404:
                raise SourceNotFound(f"no Cornerstone site {source.identifier}") from exc
            raise IncompleteRun(f"careers page failed: {exc}") from exc
        token, api = _TOKEN.search(page.text), _API_HOST.search(page.text)
        if not token or not api:
            if "careersite" not in str(page.url):
                raise SourceNotFound(f"Cornerstone site {source.identifier} redirects away")
            raise IncompleteRun("careers page without its token or API host")
        culture = _CULTURE.search(page.text)
        culture_id, culture_name = (
            (int(culture.group(1)), culture.group(2)) if culture else US_ENGLISH
        )
        return (api.group(1), token.group(1), site), culture_id, culture_name

    async def _search(
        self, session: tuple[str, str, int], ctx: FetchContext, culture_id: int, culture: str
    ) -> dict[str, dict[str, Any]]:
        api, token, site = session
        jobs: dict[str, dict[str, Any]] = {}
        rows, total = 0, None
        for number in range(1, MAX_PAGES + 1):
            payload = {
                "careerSiteId": site,
                "careerSitePageId": site,
                "pageNumber": number,
                "pageSize": PAGE_SIZE,
                "cultureId": culture_id,
                "cultureName": culture,
                "searchText": "",
                "states": [],
                "countryCodes": [],
                "cities": [],
                "placeID": "",
                "radius": None,
                "postingsWithinDays": None,
                "customFieldCheckboxKeys": [],
                "customFieldDropdowns": [],
                "customFieldRadios": [],
            }
            try:
                body = await ctx.post_json(
                    f"{api}/rec-job-search/external/jobs",
                    payload,
                    headers={"Authorization": f"Bearer {token}"},
                )
            except FetchError as exc:
                if exc.status == 401:
                    raise _TokenRefused from exc
                raise IncompleteRun(f"search page {number} failed: {exc}") from exc
            data = (body or {}).get("data") or {}
            reqs = data.get("requisitions")
            if not isinstance(reqs, list):
                raise IncompleteRun(f"search page {number} had no requisitions list")
            if total is None:
                total = int(data.get("totalCount") or 0)
            rows += len(reqs)
            for req in reqs:
                job_id = str(req.get("requisitionId") or "")
                if not job_id:
                    raise IncompleteRun("requisition without id")
                jobs.setdefault(job_id, req)
            if not reqs or rows >= total:
                break
        if rows < (total or 0):
            raise IncompleteRun(f"served {rows} of {total} requisitions")
        return jobs

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        slug, site = _parts(raw.source.identifier)
        title = "" if _blank(job.get("displayJobTitle")) else str(job["displayJobTitle"]).strip()
        description_html = "" if _blank(job.get("externalDescription")) else _unescape(job)
        locations = unique_locations(
            _place(loc) for loc in job.get("locations") or [] if isinstance(loc, dict)
        )
        url = f"{_home(slug, site)}/requisition/{raw.external_id}?c={slug}"
        return JobRecord(
            external_id=raw.external_id,
            title=title,
            # The search doesn't name the employer; it comes from the source row.
            company=raw.source.company_name or slug,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),  # applications start on the job page
            remote=RemoteStatus.REMOTE if mentions_remote(*locations) else None,
            posted_at=_date(job.get("postingEffectiveDate"), str(job.get("_culture") or "")),
            requisition_id=raw.external_id,
        )


def _unescape(job: dict[str, Any]) -> str:
    """The advert text arrives HTML-escaped ("&lt;p&gt;")."""
    return html.unescape(str(job.get("externalDescription") or "")).strip()


def _blank(value: Any) -> bool:
    text = html.unescape(str(value or ""))
    return not text.strip() or bool(_UNFILLED.match(text))


def _unfilled(job: dict[str, Any]) -> bool:
    return _blank(job.get("displayJobTitle")) or _blank(job.get("externalDescription"))


def _place(loc: dict[str, Any]) -> str:
    parts = [loc.get("city"), loc.get("state"), loc.get("country")]
    return clean_location(", ".join(str(p).strip() for p in parts if p and str(p).strip()))


def _date(value: Any, culture: str) -> datetime | None:
    """Dates follow the site's culture: "11/10/2026" in en-US is month first, "19/11/2026"
    in en-GB and most others is day first."""
    found = _DATE.match(str(value or "").strip())
    if not found:
        return None
    a, b, year = (int(n) for n in found.groups())
    month, day = (a, b) if culture.lower() in {"en-us", "es-us"} else (b, a)
    try:
        return datetime(year, month, day, tzinfo=UTC)
    except ValueError:
        return None
