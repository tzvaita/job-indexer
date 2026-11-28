"""Polymer job boards (`jobs.polymer.co/{slug}`). See docs/connectors/polymer.md.

The board pages sit behind a Cloudflare JavaScript check for plain clients, but the
public API on `api.polymer.co` that the boards use answers plain HTTP (checked live on
2026-11-28): a paged list per organisation, then one call per job for the description.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import quote, urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    employment_type,
    html_to_text,
    parse_salary_text,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

API = "https://api.polymer.co/v1/hire/organizations"
BOARDS = "https://jobs.polymer.co"
MAX_PAGES = 200
_NOT_SLUGS = {"robots.txt", "sitemap.xml", "favicon.ico", "_next", "packs", "blog", "features"}


class PolymerConnector(PublicFeedConnector):
    platform: ClassVar[str] = "polymer"
    name: ClassVar[str] = "Polymer"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,  # salary_pretty, when the employer shows one
        "employment_type": True,  # kind
        "remote": True,  # remoteness_pretty
        "posted_at": True,  # published_at
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description is only in the per-job call

    def detect(self, url: str) -> SourceRef | None:
        """`jobs.polymer.co/{slug}` or `/{slug}/{job id}`, and the API's own URLs."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        segments = [s for s in parts.path.split("/") if s]
        slug = None
        if host == "jobs.polymer.co" and segments:
            slug = segments[0]
        elif host == "api.polymer.co" and segments[:3] == ["v1", "hire", "organizations"]:
            slug = segments[3] if len(segments) > 3 else None
        if not slug or slug.lower() in _NOT_SLUGS or slug.startswith("applicant-tracking"):
            return None
        slug = slug.lower()
        return SourceRef(platform=self.platform, identifier=slug, url=f"{BOARDS}/{quote(slug)}")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """`?page=N` from 1 (50 jobs a page) until `meta.is_last`. On this endpoint
        `meta.total` is the number of **pages** (Polymer's API docs; Eli: 11 jobs,
        `total` 1), so every page up to it must arrive. An unknown organisation answers
        422 "could not be found"."""
        url = f"{API}/{quote(source.identifier)}/jobs"
        seen: set[str] = set()
        page, pages, fetched = 1, None, 0
        for _ in range(MAX_PAGES):
            try:
                body = await ctx.get_json(url, params={"page": page})
            except FetchError as exc:
                if page == 1 and exc.status in (404, 422):
                    raise SourceNotFound(f"no Polymer organisation {source.identifier}") from exc
                raise IncompleteRun(f"page {page} failed: {exc}") from exc
            items = body.get("items") if isinstance(body, dict) else None
            meta = body.get("meta") if isinstance(body, dict) else None
            if not isinstance(items, list) or not isinstance(meta, dict):
                raise IncompleteRun(f"unexpected response shape on page {page}")
            fetched += 1
            if isinstance(meta.get("total"), int):
                pages = meta["total"]
            for job in items:
                job_id = str(job.get("id") or job.get("job_id") or "")
                if not job_id:
                    raise IncompleteRun(f"job without id on page {page}")
                if job_id not in seen:
                    seen.add(job_id)
                    yield RawJob(source=source, external_id=job_id, data=job)
            if meta.get("is_last") is True or not items:
                break
            page = int(meta.get("next_page") or page + 1)
        else:
            raise IncompleteRun(f"more than {MAX_PAGES} pages")
        if pages is not None and fetched < pages:
            raise IncompleteRun(f"read {fetched} of {pages} pages")

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        url = f"{API}/{quote(raw.source.identifier)}/jobs/{quote(raw.external_id)}"
        raw.detail = await ctx.get_json(url)
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}

        def pick(key: str) -> Any:
            value = detail.get(key)
            return value if value not in (None, "") else job.get(key)

        description_html = str(detail.get("description") or "")
        location = clean_location(pick("display_location")) or clean_location(
            ", ".join(str(p) for p in (pick("city"), pick("state_region"), pick("country")) if p)
        )
        remote = _remote(pick("remoteness_pretty"))
        if not location and remote == RemoteStatus.REMOTE:
            # A remote job may name no place; say where it's open if it's restricted.
            countries = [str(c) for c in (pick("remote_restriction_country_list") or []) if c]
            location = f"Remote ({', '.join(countries)})" if countries else "Remote"
        url = canonical_url(
            str(pick("job_post_url") or f"{BOARDS}/{raw.source.identifier}/{raw.external_id}")
        )
        return JobRecord(
            external_id=raw.external_id,
            title=str(pick("title") or "").strip(),
            company=str(pick("organization_name") or "")
            or raw.source.company_name
            or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=location,
            locations=[location] if location else [],
            source_url=url,
            apply_url=url,  # the application form is on the job page
            salary=parse_salary_text(pick("salary_pretty")),
            employment_type=employment_type(pick("kind") or pick("kind_pretty")),
            remote=remote,
            posted_at=_time(pick("published_at") or pick("created_at")),
        )


def _remote(value: Any) -> RemoteStatus | None:
    """Seen 2026-11-28: "No remote", "Hybrid", "Remote", "Remote friendly"."""
    text = str(value or "").lower().strip()
    if text.startswith(("no remote", "not remote")):
        return RemoteStatus.ONSITE
    if "hybrid" in text:
        return RemoteStatus.HYBRID
    if "remote" in text:
        return RemoteStatus.REMOTE
    if text.replace("-", "").replace(" ", "") in ("onsite", "inoffice", "inperson"):
        return RemoteStatus.ONSITE
    return None


def _time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
