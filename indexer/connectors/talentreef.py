"""talentReef career pages (apply.jobappnetwork.com/{alias}). See docs/connectors/talentreef.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from decimal import Decimal, InvalidOperation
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
from indexer.records import JobRecord, RemoteStatus, Salary, SalaryPeriod
from indexer.transport import FetchContext, FetchError

PAGE_SITE = "https://apply.jobappnetwork.com"
API = "https://prod-kong.internal.talentreef.com/apply"
_ALIAS = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
PAGE_SIZE = 100
RESULT_WINDOW = 10_000
_PERIOD = {"annual": SalaryPeriod.YEAR, "hourly": SalaryPeriod.HOUR, "monthly": SalaryPeriod.MONTH,
           "weekly": SalaryPeriod.WEEK, "daily": SalaryPeriod.DAY}  # fmt: skip


class TalentReefConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "talentreef"
    name: ClassVar[str] = "talentReef"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # min/maxCompensation, when published
        "employment_type": True,  # contractType
        "remote": False,  # only when the place says so
        "posted_at": True,  # createdDate
        "requisition_id": True,  # jobId
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = False  # the search carries each posting's description

    def detect(self, url: str) -> SourceRef | None:
        """`apply.jobappnetwork.com/{alias}`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        segments = [s for s in parts.path.split("/") if s]
        if parts.netloc.lower() != "apply.jobappnetwork.com" or not segments:
            return None
        alias = segments[0].lower()
        if not _ALIAS.match(alias) or alias == "apply":
            return None
        return SourceRef(platform=self.platform, identifier=alias, url=f"{PAGE_SITE}/{alias}")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The career page's settings (`careerPages/alias/{alias}`: its clients and any brand
        or location filter), then the posting search those settings describe, 100 a hit
        page, until its total is served."""
        alias = source.identifier.lower()
        try:
            pages = await ctx.get_json(f"{API}/careerPages/alias/{alias}")
        except FetchError as exc:
            if exc.status in (404, 410):
                raise SourceNotFound(f"no talentReef career page '{alias}'") from exc
            raise IncompleteRun(f"career page settings failed: {exc}") from exc
        if not isinstance(pages, list) or not pages:
            raise SourceNotFound(f"no talentReef career page '{alias}'")
        page = pages[0]
        clients = [
            str(c.get("legacyClientId"))
            for c in page.get("clients") or []
            if c.get("legacyClientId")
        ]
        clients = clients or ([str(page["clientId"])] if page.get("clientId") else [])
        if not clients:
            raise IncompleteRun("career page names no client")
        filters: list[dict[str, Any]] = [{"terms": {"clientId": clients}}]
        if page.get("brandIds"):
            filters.append({"terms": {"brandId": [str(b) for b in page["brandIds"]]}})
        if page.get("locationIds"):
            filters.append({"terms": {"location.id": page["locationIds"]}})
        query = {
            "bool": {
                "filter": filters,
                "must_not": [{"term": {"internalOrExternal": "internalOnly"}}],
            }
        }
        seen: set[str] = set()
        served, total, offset = 0, None, 0
        while total is None or offset < total:
            # A stable order across pages; postingUuid can't be sorted on (204), jobId can.
            body = {"from": offset, "size": PAGE_SIZE, "query": query, "track_total_hits": True,
                    "sort": [{"createdDate": "desc"}, {"jobId": "asc"}]}  # fmt: skip
            try:
                result = await ctx.post_json(f"{API}/proxy-es/search-en-us/posting/_search", body)
            except FetchError as exc:
                raise IncompleteRun(f"search at {offset} failed: {exc}") from exc
            hits = (result or {}).get("hits") or {}
            if total is None:
                found = hits.get("total")
                total = int(found.get("value") if isinstance(found, dict) else found or 0)
                if total > RESULT_WINDOW:
                    raise IncompleteRun(f"{total} postings is past the {RESULT_WINDOW}-hit window")
            rows = hits.get("hits") or []
            served += len(rows)
            for row in rows:
                posting = row.get("_source") or {}
                job_id = str(posting.get("postingUuid") or row.get("_id") or "")
                if not job_id:
                    raise IncompleteRun("posting without an id")
                if job_id not in seen:
                    seen.add(job_id)
                    yield RawJob(source=source, external_id=job_id, data=posting)
            if not rows:
                break
            offset += len(rows)  # a server may serve fewer than asked
        if served < (total or 0):
            raise IncompleteRun(f"served {served} of {total} postings")

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        address = job.get("address") or {}
        place = ", ".join(
            str(p)
            for p in (
                address.get("city"),
                address.get("stateOrProvince") or job.get("stateOrProvinceFull"),
                address.get("country"),
            )
            if p  # fmt: skip
        )
        locations = unique_locations([clean_location(place)]) if place else []
        path = str(job.get("url") or "")
        url = (
            f"{PAGE_SITE}{path}"
            if path.startswith("/")
            else (path or f"{PAGE_SITE}/{raw.source.identifier}")
        )
        description_html = str(job.get("description") or "")
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("title") or "").strip(),
            company=job.get("brand") or job.get("clientName") or raw.source.company_name or "",
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),
            salary=_salary(job),
            employment_type=employment_type(
                re.sub(r"(?<!^)([A-Z])", r" \1", str(job.get("contractType") or ""))
            ),
            remote=RemoteStatus.REMOTE if mentions_remote(*locations) else None,
            posted_at=jsonld.parse_date(job.get("createdDate")),
            requisition_id=str(job.get("jobId") or "") or None,
        )


def _salary(job: dict[str, Any]) -> Salary | None:
    if str(job.get("pubCompensation")) != "1":
        return None  # the employer hasn't published pay
    low, high = _amount(job.get("minCompensation")), _amount(job.get("maxCompensation"))
    if low is None and high is None:
        return None
    kind = str(job.get("maxCompensationType") or job.get("minCompensationType") or "").lower()
    raw = f"{low or ''} - {high or ''} {kind}".strip()
    return Salary(
        min=low or high, max=high or low, currency=None, period=_PERIOD.get(kind), raw=raw
    )


def _amount(value: Any) -> Decimal | None:
    try:
        amount = Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None
    return amount if amount else None
