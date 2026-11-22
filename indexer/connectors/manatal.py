"""Manatal career pages ({company}.careers-page.com). See docs/connectors/manatal.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    html_to_text,
    mentions_remote,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

API = "https://www.careers-page.com/api/v1.0/c/{slug}/jobs/"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
MAX_PAGES = 200


class ManatalConnector(PublicFeedConnector):
    platform: ClassVar[str] = "manatal"
    name: ClassVar[str] = "Manatal"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,  # only when the employer makes it visible; not in the public list
        "employment_type": False,
        "remote": False,  # only when the place says so
        "posted_at": False,
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = False  # the list carries each job's full description

    def detect(self, url: str) -> SourceRef | None:
        """`{company}.careers-page.com` or `www.careers-page.com/{company}`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        if not host.endswith("careers-page.com"):
            return None
        if host in ("careers-page.com", "www.careers-page.com"):
            segments = [s for s in parts.path.split("/") if s]
            slug = segments[0].lower() if segments else ""
        else:
            slug = host.split(".")[0]
        if not _SLUG.match(slug) or slug in ("www", "api"):
            return None
        return SourceRef(
            platform=self.platform, identifier=slug, url=f"https://{slug}.careers-page.com/"
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The public jobs API, paged by its `next` link until `count` jobs are read."""
        slug = source.identifier.lower()
        url: str | None = API.format(slug=slug)
        seen: set[str] = set()
        total: int | None = None
        for page in range(MAX_PAGES):
            if not url:
                break
            try:
                body = await ctx.get_json(url)
            except FetchError as exc:
                if page == 0 and exc.status in (404, 410):
                    raise SourceNotFound(f"no Manatal careers page '{slug}'") from exc
                raise IncompleteRun(f"jobs page {page} failed: {exc}") from exc
            results = (body or {}).get("results")
            if not isinstance(results, list):
                raise IncompleteRun(f"jobs page {page} had no results")
            if total is None:
                total = int((body or {}).get("count") or 0)
            for job in results:
                job_id = str(job.get("id") or "")
                if not job_id:
                    raise IncompleteRun("job without id")
                if job_id not in seen:
                    seen.add(job_id)
                    yield RawJob(source=source, external_id=job_id, data=job)
            nxt = (body or {}).get("next")
            url = nxt if nxt and urlsplit(nxt).netloc.endswith("careers-page.com") else None
        if len(seen) < (total or 0):
            raise IncompleteRun(f"found {len(seen)} of {total} jobs")

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        slug = raw.source.identifier.lower()
        place = job.get("location_display") or ", ".join(
            str(p) for p in (job.get("city"), job.get("state"), job.get("country")) if p
        )
        locations = unique_locations([clean_location(str(place))]) if place else []
        # The page that names the job (checked live): www.careers-page.com/{slug}/job/{hash}.
        url = f"https://www.careers-page.com/{slug}/job/{job.get('hash') or raw.external_id}"
        description_html = str(job.get("description") or "")
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("position_name") or "").strip(),
            # The list doesn't name the employer; it comes from the source row.
            company=raw.source.company_name or slug,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),
            remote=RemoteStatus.REMOTE if mentions_remote(*locations) else None,
        )
