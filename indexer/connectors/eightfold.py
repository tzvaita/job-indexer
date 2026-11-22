"""Eightfold AI career sites ({tenant}.eightfold.ai). See docs/connectors/eightfold.md."""

from __future__ import annotations

import html
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.hidden_json import HiddenJsonConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    employment_type,
    html_to_text,
    mentions_remote,
    parse_salary_text,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

_LABEL = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
_PAGE_DOMAIN = re.compile(r"[?&]domain=([a-z0-9.-]+\.[a-z]{2,})", re.I)
# The page's own config block: "domain": "dolby.com" (HTML-escaped in the page).
_CONFIG_DOMAIN = re.compile(r'"domain"\s*:\s*"([a-z0-9.-]+\.[a-z]{2,})"', re.I)
PAGE_SIZE = 10  # the server's own cap
MAX_PAGES = 1000
# The search serves nothing past this many rows (Starbucks: 10,000 of 21,513).
RESULT_WINDOW = 10_000
_WORKPLACE = {
    "remote": RemoteStatus.REMOTE,
    "hybrid": RemoteStatus.HYBRID,
    "onsite": RemoteStatus.ONSITE,
}


def _parts(identifier: str) -> tuple[str, str | None]:
    """`{tenant}.eightfold.ai[/{company domain}]` → (base URL, domain or None)."""
    host, _, domain = identifier.partition("/")
    return f"https://{host}", (domain or None)


class EightfoldConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "eightfold"
    name: ClassVar[str] = "Eightfold AI"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # efcustomTextSalary, when the employer fills it
        "employment_type": False,  # tenant-specific custom fields only
        "remote": True,  # workLocationOption
        "posted_at": True,  # postedTs
        "requisition_id": True,  # displayJobId
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = True  # the description comes from position_details

    def detect(self, url: str) -> SourceRef | None:
        """`{tenant}.eightfold.ai/careers[?domain=x.com]`; identifier `host[/domain]`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        if not host.endswith(".eightfold.ai") or host.count(".") != 2:
            return None
        if not _LABEL.match(host.split(".")[0]) or host.startswith(("www.", "app.", "api.")):
            return None
        domain = (parse_qs(parts.query).get("domain") or [""])[0].lower()
        identifier = f"{host}/{domain}" if _DOMAIN.match(domain) else host
        return SourceRef(
            platform=self.platform, identifier=identifier, url=f"https://{host}/careers"
        )

    async def _domain(self, base: str, ctx: FetchContext) -> str:
        """The company domain the search needs, from the careers page's own links."""
        try:
            response = await ctx.get(f"{base}/careers")
        except FetchError as exc:
            if exc.status == 404:
                raise SourceNotFound(f"no Eightfold careers site at {base}") from exc
            raise IncompleteRun(f"careers page failed: {exc}") from exc
        text = html.unescape(response.text)
        found = _PAGE_DOMAIN.search(text) or _CONFIG_DOMAIN.search(text)
        if not found:
            raise IncompleteRun("careers page names no company domain")
        return found.group(1).lower()

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Search pages of ten (`start=0,10,..`); `data.count` is the number of rows, and
        the run fails unless that many are served."""
        base, domain = _parts(source.identifier)
        domain = domain or await self._domain(base, ctx)
        seen: set[str] = set()
        rows = 0
        total: int | None = None
        start = 0
        for _ in range(MAX_PAGES):
            params = {"domain": domain, "query": "", "start": start, "sort_by": "timestamp"}
            try:
                body = await ctx.get_json(f"{base}/api/pcsx/search", params=params)
            except FetchError as exc:
                if start == 0 and exc.status in (404, 422):
                    raise SourceNotFound(f"no Eightfold site {source.identifier}") from exc
                if start == 0 and exc.status == 403:
                    # "PCSX is not enabled for this user": the tenant hasn't turned on the
                    # newer search, which isn't bot blocking. The older jobs API serves it.
                    async for raw in self._list_v2(source, base, domain, ctx):
                        yield raw
                    return
                raise IncompleteRun(f"search at {start} failed: {exc}") from exc
            data = (body or {}).get("data") or {}
            positions = data.get("positions")
            if not isinstance(positions, list):
                raise IncompleteRun(f"search at {start} had no positions list")
            count = data.get("count")
            if total is None:
                total = int(count or 0)
                if total > RESULT_WINDOW:
                    raise IncompleteRun(f"{total} rows is past the {RESULT_WINDOW}-row window")
            rows += len(positions)
            for position in positions:
                job_id = str(position.get("id") or "")
                if not job_id:
                    raise IncompleteRun("position without id")
                if job_id in seen:
                    continue
                seen.add(job_id)
                yield RawJob(
                    source=source, external_id=job_id, data={**position, "_domain": domain}
                )
            start += PAGE_SIZE
            if not positions or start >= total:
                break
        # The count is of rows, and a job can fill more than one (Morgan Stanley: 1,137
        # rows, 1,124 jobs, under any sort), so rows served are checked, not unique jobs.
        if rows < (total or 0):
            raise IncompleteRun(f"served {rows} of {total} rows ({len(seen)} jobs)")

    async def _list_v2(
        self, source: SourceRef, base: str, domain: str, ctx: FetchContext
    ) -> AsyncIterator[RawJob]:
        """`/api/apply/v2/jobs?domain=&start=&num=`: ten a page, `count` jobs. Positions are
        mapped onto the newer search's field names, so `normalise` reads both."""
        seen: set[str] = set()
        total: int | None = None
        start = 0
        for _ in range(MAX_PAGES):
            params = {"domain": domain, "start": start, "num": PAGE_SIZE}
            try:
                body = await ctx.get_json(f"{base}/api/apply/v2/jobs", params=params)
            except FetchError as exc:
                raise IncompleteRun(f"jobs (older API) at {start} failed: {exc}") from exc
            positions = (body or {}).get("positions")
            if not isinstance(positions, list):
                raise IncompleteRun(f"jobs (older API) at {start} had no positions list")
            if total is None:
                total = int((body or {}).get("count") or 0)
            for position in positions:
                job_id = str(position.get("id") or "")
                if not job_id:
                    raise IncompleteRun("position without id")
                if job_id in seen:
                    continue
                seen.add(job_id)
                yield RawJob(
                    source=source,
                    external_id=job_id,
                    data={
                        "name": position.get("posting_name") or position.get("name"),
                        "locations": position.get("locations") or [position.get("location")],
                        "postedTs": position.get("t_create"),
                        "workLocationOption": position.get("work_location_option"),
                        "displayJobId": position.get("display_job_id"),
                        "positionUrl": f"/careers/job/{job_id}",
                        "_domain": domain,
                        "_api": "v2",
                    },
                )
            start += PAGE_SIZE
            if not positions or start >= total:
                break
        if len(seen) < (total or 0):
            raise IncompleteRun(f"found {len(seen)} of {total} jobs (older API)")

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        base, _ = _parts(raw.source.identifier)
        if raw.data.get("_api") == "v2":
            body = await ctx.get_json(
                f"{base}/api/apply/v2/jobs/{raw.external_id}",
                params={"domain": raw.data.get("_domain")},
            )
            raw.detail = {
                "jobDescription": (body or {}).get("job_description"),
                "publicUrl": (body or {}).get("canonicalPositionUrl"),
            }
            return raw
        body = await ctx.get_json(
            f"{base}/api/pcsx/position_details",
            params={"position_id": raw.external_id, "domain": raw.data.get("_domain"), "hl": "en"},
        )
        data = (body or {}).get("data") or {}
        raw.detail = {
            k: data.get(k)
            for k in ("jobDescription", "publicUrl", "efcustomTextSalary", "standardizedLocations")
        }
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        base, _ = _parts(raw.source.identifier)
        places = detail.get("standardizedLocations") or job.get("standardizedLocations") or []
        places = places or job.get("locations") or []
        locations = unique_locations(clean_location(p) for p in _drop_partial(places) if p)
        remote = _WORKPLACE.get(str(job.get("workLocationOption") or "").lower())
        if remote is None and mentions_remote(*locations):
            remote = RemoteStatus.REMOTE
        page = f"{base}{job.get('positionUrl') or f'/careers/job/{raw.external_id}'}"
        description_html = str(detail.get("jobDescription") or "")
        salary_text = _text(detail.get("efcustomTextSalary"))
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("name") or "").strip(),
            company=raw.source.company_name or str(job.get("_domain") or raw.source.identifier),
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=str(detail.get("publicUrl") or page),
            apply_url=canonical_url(page),  # applications start on the job page
            salary=parse_salary_text(salary_text),
            employment_type=employment_type(_text(job.get("efcustomTextEmploymentType"))),
            remote=remote,
            posted_at=_epoch(job.get("postedTs")),
            requisition_id=str(job.get("displayJobId") or "") or None,
        )


def _drop_partial(places: list[str]) -> list[str]:
    """Drop entries that are only the tail of another ("CA,US" beside "San Jose, CA, US")."""
    split = [[p.strip().lower() for p in str(place).split(",") if p.strip()] for place in places]
    kept = []
    for place, parts in zip(places, split, strict=True):
        longer = any(
            len(other) > len(parts) and other[-len(parts) :] == parts for other in split if parts
        )
        if not longer:
            kept.append(str(place))
    return kept


def _text(value: Any) -> str | None:
    if isinstance(value, list):
        value = ", ".join(str(v) for v in value if v)
    return str(value).strip() or None if value else None


def _epoch(value: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value), tz=UTC) if value else None
    except (TypeError, ValueError, OverflowError):
        return None
