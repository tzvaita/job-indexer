"""Workday career sites. See docs/connectors/workday.md.

The site's own search API: POST `/wday/cxs/{company}/{site}/jobs`, 20 results a page,
and at most 2,000 per query (the reported total stops at 2,000 and paging past it
loops back). Larger sites are listed by splitting the search on facets until every
part is under the cap.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any, ClassVar
from urllib.parse import quote, urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.hidden_json import HiddenJsonConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    employment_type,
    html_to_text,
    jsonld,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

PAGE_SIZE = 20  # the API refuses more
CAP = 2000  # results reachable per query
_HOST = re.compile(r"^([a-z0-9][a-z0-9-]*)\.(wd\d+)\.myworkdayjobs\.com$")
_LOCALE = re.compile(r"^[a-z]{2}-[A-Za-z]{2}$")
# Facets to split a capped search by, in order of preference. Others are used after.
SPLIT_ORDER = ("jobFamilyGroup", "Location_Country", "locationMainGroup", "timeType")
SKIP_FACETS = {"distance"}
_REMOTE = {
    "remote": RemoteStatus.REMOTE,
    "fully remote": RemoteStatus.REMOTE,
    "hybrid": RemoteStatus.HYBRID,
    "on-site": RemoteStatus.ONSITE,
    "onsite": RemoteStatus.ONSITE,
    "on site": RemoteStatus.ONSITE,
}


def _parts(identifier: str) -> tuple[str, str, str]:
    """`company.wdN/site` -> (host, company, site)."""
    tenant, _, site = identifier.partition("/")
    company, _, instance = tenant.partition(".")
    if not (company and instance and site):
        raise IncompleteRun(f"identifier must be company.wdN/site, got '{identifier}'")
    return f"{company}.{instance}.myworkdayjobs.com", company, site


class WorkdayConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "workday"
    name: ClassVar[str] = "Workday"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,
        "employment_type": True,  # timeType
        "remote": True,  # remoteType
        "posted_at": True,  # startDate (detail)
        "requisition_id": True,  # jobReqId
    }
    # Cloudflare fronts every tenant and answered 429 at about 1 request/second across
    # tenants (2026-11-21). The limit is per domain, so this is shared by all of them.
    transport = Transport(client="http", rate_per_host=0.25)
    has_detail = True

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        match = _HOST.match(parts.netloc.lower())
        segments = [s for s in parts.path.split("/") if s]
        if segments and _LOCALE.match(segments[0]):
            segments = segments[1:]
        if not match or not segments or segments[0] in {"wday", "job"}:
            return None
        company, instance = match.groups()
        site = segments[0].lower()
        return SourceRef(
            platform=self.platform,
            identifier=f"{company}.{instance}/{site}",
            url=f"https://{company}.{instance}.myworkdayjobs.com/{site}",
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        host, company, site = _parts(source.identifier)
        api = f"https://{host}/wday/cxs/{quote(company)}/{quote(site)}/jobs"
        seen: dict[str, dict[str, Any]] = {}
        try:
            first = await _page(ctx, api, {}, 0)
        except FetchError as exc:
            if exc.status in (404, 422):
                raise SourceNotFound(f"no Workday site '{source.identifier}'") from exc
            raise IncompleteRun(f"search failed: {exc}") from exc
        await _collect(ctx, api, {}, first, set(), seen)
        if (first.get("total") or 0) >= CAP:
            expected = _true_total(first.get("facets") or [])
            if expected and len(seen) < expected:
                raise IncompleteRun(
                    f"split search found {len(seen)} jobs, the facets count {expected}"
                )
        for path, posting in seen.items():
            yield RawJob(source=source, external_id=path, data=posting)

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        host, company, site = _parts(raw.source.identifier)
        url = f"https://{host}/wday/cxs/{quote(company)}/{quote(site)}{raw.external_id}"
        body = await ctx.get_json(url)
        info = body.get("jobPostingInfo") or {}
        keep = ("id", "title", "location", "additionalLocations", "startDate", "timeType",
                "jobReqId", "remoteType", "externalUrl", "jobDescription", "country")  # fmt: skip
        raw.detail = {k: info.get(k) for k in keep if info.get(k) is not None}
        raw.detail["hiringOrganization"] = (body.get("hiringOrganization") or {}).get("name")
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        posting = raw.data
        detail = raw.detail or {}
        host, _, site = _parts(raw.source.identifier)
        description_html = detail.get("jobDescription") or ""
        locations = unique_locations(
            [
                detail.get("location") or posting.get("locationsText"),
                *(detail.get("additionalLocations") or []),
            ]
        )
        url = detail.get("externalUrl") or f"https://{host}/{site}{raw.external_id}"
        remote_text = (detail.get("remoteType") or posting.get("remoteType") or "").lower()
        bullet = (posting.get("bulletFields") or [None])[0]
        return JobRecord(
            external_id=raw.external_id,
            title=(detail.get("title") or posting.get("title") or "").strip(),
            company=raw.source.company_name
            or detail.get("hiringOrganization")
            or raw.source.identifier.split(".")[0],
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=clean_location(locations[0]) if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(f"{url.rstrip('/')}/apply"),
            employment_type=employment_type(detail.get("timeType")),
            remote=_REMOTE.get(remote_text),
            posted_at=jsonld.parse_date(detail.get("startDate")),
            requisition_id=detail.get("jobReqId") or bullet,
        )


async def _page(
    ctx: FetchContext, api: str, facets: dict[str, list[str]], offset: int
) -> dict[str, Any]:
    body = await ctx.post_json(
        api, {"appliedFacets": facets, "limit": PAGE_SIZE, "offset": offset, "searchText": ""}
    )
    if not isinstance(body, dict) or not isinstance(body.get("jobPostings"), list):
        raise IncompleteRun(f"unexpected search response at offset={offset}")
    return body


async def _collect(
    ctx: FetchContext,
    api: str,
    facets: dict[str, list[str]],
    first: dict[str, Any],
    used: set[str],
    seen: dict[str, dict[str, Any]],
) -> None:
    """Page one search fully, or split it on a facet when it is at the cap.

    `total` is only reported on the first page (later pages say 0).
    """
    total = first.get("total") or 0
    if total < CAP:
        page, offset, got = first, 0, 0
        while True:
            for posting in page["jobPostings"]:
                path = posting.get("externalPath")
                if not path:
                    raise IncompleteRun("posting without externalPath")
                got += 1
                # "Posted 3 Days Ago" changes daily; keep it out of the listing hash.
                seen.setdefault(path, {k: v for k, v in posting.items() if k != "postedOn"})
            offset += PAGE_SIZE
            if offset >= total or not page["jobPostings"]:
                break
            try:
                page = await _page(ctx, api, facets, offset)
            except FetchError as exc:
                raise IncompleteRun(f"page at offset={offset} failed: {exc}") from exc
        if got < total:
            raise IncompleteRun(f"search {facets or 'all'} gave {got} of {total} postings")
        return

    facet = _choose_facet(first.get("facets") or [], used)
    if facet is None:
        raise IncompleteRun(f"search {facets or 'all'} is over {CAP} and can't be split further")
    param, values = facet
    for value in values:
        if not value.get("count"):
            continue
        sub = {**facets, param: [value["id"]]}
        try:
            part = await _page(ctx, api, sub, 0)
        except FetchError as exc:
            raise IncompleteRun(f"split search {sub} failed: {exc}") from exc
        await _collect(ctx, api, sub, part, used | {param}, seen)


def _flatten(facets: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """(parameter, values) for every facet, including ones nested in a group."""
    flat = []
    for facet in facets:
        values = facet.get("values") or []
        nested = [v for v in values if "facetParameter" in v]
        if nested:
            flat += _flatten(nested)
        elif facet.get("facetParameter"):
            flat.append((facet["facetParameter"], [v for v in values if "id" in v]))
    return flat


def _choose_facet(
    facets: list[dict[str, Any]], used: set[str]
) -> tuple[str, list[dict[str, Any]]] | None:
    options = [(p, v) for p, v in _flatten(facets) if p not in used and p not in SKIP_FACETS and v]
    options.sort(key=lambda o: SPLIT_ORDER.index(o[0]) if o[0] in SPLIT_ORDER else len(SPLIT_ORDER))
    return options[0] if options else None


def _true_total(facets: list[dict[str, Any]]) -> int | None:
    """Every job has a time type, so that facet's counts add up to the real total."""
    for param, values in _flatten(facets):
        if param == "timeType":
            return sum(v.get("count") or 0 for v in values)
    return None
