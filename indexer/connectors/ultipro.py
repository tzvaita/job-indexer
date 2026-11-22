"""UKG Pro Recruiting (UltiPro) job boards. See docs/connectors/ultipro.md."""

from __future__ import annotations

import json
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
    html_to_text,
    jsonld,
    mentions_remote,
    unique_locations,
)
from indexer.records import EmploymentType, JobRecord, RemoteStatus, Salary
from indexer.transport import FetchContext, FetchError

_HOST = re.compile(r"^recruiting\d*\.ultipro\.(com|ca)$")
_TENANT = re.compile(r"^[A-Za-z0-9]+$")
_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_DETAIL = "new US.Opportunity.CandidateOpportunityDetail("
PAGE_SIZE = 50
MAX_PAGES = 400
# ISO 3166 alpha-3 codes UKG uses, for the common ones; others are kept as given.
_COUNTRY = {"USA": "US", "CAN": "CA", "GBR": "GB", "AUS": "AU", "MEX": "MX", "IND": "IN"}


def _parts(identifier: str) -> str:
    """`host/tenant/board` → the board's base URL."""
    pieces = identifier.split("/")
    if len(pieces) != 3 or not _HOST.match(pieces[0]) or not _TENANT.match(pieces[1]):
        raise IncompleteRun(f"identifier must be host/tenant/board, got '{identifier}'")
    if not _GUID.match(pieces[2]):
        raise IncompleteRun(f"identifier must be host/tenant/board, got '{identifier}'")
    host, tenant, board = pieces
    # Tenant codes are upper-case on UKG's own links (SOU1053SRGG); paths ignore case.
    return f"https://{host}/{tenant.upper()}/JobBoard/{board.lower()}"


class UltiProConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "ultipro"
    name: ClassVar[str] = "UKG Pro Recruiting (UltiPro)"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # PayRange, when the employer publishes it
        "employment_type": True,  # FullTime
        "remote": False,  # JobLocationType 2, or the place
        "posted_at": True,  # PostedDate
        "requisition_id": True,  # RequisitionNumber
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description is on the opportunity page

    def detect(self, url: str) -> SourceRef | None:
        """`recruiting{N}.ultipro.com/{TENANT}/JobBoard/{board guid}`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        segments = [s for s in parts.path.split("/") if s]
        if not _HOST.match(host) or len(segments) < 3 or segments[1].lower() != "jobboard":
            return None
        tenant, board = segments[0], segments[2]
        if not _TENANT.match(tenant) or not _GUID.match(board):
            return None
        identifier = f"{host}/{tenant.lower()}/{board.lower()}"
        return SourceRef(platform=self.platform, identifier=identifier, url=_parts(identifier))

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The board's own search, `POST …/JobBoardView/LoadSearchResults`, 50 a page,
        until `totalCount` rows are served."""
        base = _parts(source.identifier)
        seen: set[str] = set()
        rows, total = 0, None
        for page in range(MAX_PAGES):
            payload = {
                "opportunitySearch": {
                    "Top": PAGE_SIZE,
                    "Skip": page * PAGE_SIZE,
                    "QueryString": "",
                    "OrderBy": [
                        {
                            "Value": "postedDateDesc",
                            "PropertyName": "PostedDate",
                            "Ascending": False,
                        }
                    ],
                    "Filters": [],
                },
                "matchCriteria": {},
            }
            try:
                body = await ctx.post_json(f"{base}/JobBoardView/LoadSearchResults", payload)
            except FetchError as exc:
                if page == 0 and exc.status in (404, 410):
                    raise SourceNotFound(f"no UKG job board {source.identifier}") from exc
                raise IncompleteRun(f"search page {page} failed: {exc}") from exc
            if not isinstance(body, dict) or not isinstance(body.get("opportunities"), list):
                if page == 0:
                    raise SourceNotFound(f"UKG job board {source.identifier} answers no search")
                raise IncompleteRun(f"search page {page} had no opportunities list")
            found = body["opportunities"]
            if total is None:
                total = int(body.get("totalCount") or 0)
            rows += len(found)
            for item in found:
                job_id = str(item.get("Id") or "")
                if not job_id:
                    raise IncompleteRun("opportunity without Id")
                if job_id not in seen:
                    seen.add(job_id)
                    yield RawJob(source=source, external_id=job_id, data=item)
            if not found or rows >= total:
                break
        if rows < (total or 0):
            raise IncompleteRun(f"served {rows} of {total} opportunities")

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        base = _parts(raw.source.identifier)
        response = await ctx.get(
            f"{base}/OpportunityDetail", params={"opportunityId": raw.external_id}
        )
        raw.detail = _detail_object(response.text)
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        base = _parts(raw.source.identifier)
        locations = unique_locations(
            _place(loc) for loc in (detail.get("Locations") or job.get("Locations") or [])
        )
        remote = RemoteStatus.REMOTE if detail.get("JobLocationType") == 2 else None
        if remote is None and mentions_remote(*locations):
            remote = RemoteStatus.REMOTE
        full_time = detail.get("FullTime", job.get("FullTime"))
        url = f"{base}/OpportunityDetail?opportunityId={raw.external_id}"
        description_html = str(detail.get("Description") or "")
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("Title") or "").strip(),
            # The board doesn't name the employer; it comes from the source row.
            company=raw.source.company_name or raw.source.identifier.split("/")[1].upper(),
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),  # applications start on the opportunity page
            salary=_salary(detail),
            employment_type={True: EmploymentType.FULL_TIME, False: EmploymentType.PART_TIME}.get(
                full_time
            ),
            remote=remote,
            posted_at=jsonld.parse_date(job.get("PostedDate")),
            requisition_id=str(job.get("RequisitionNumber") or "") or None,
        )


def _detail_object(page: str) -> dict[str, Any]:
    """The JSON object passed to `new US.Opportunity.CandidateOpportunityDetail(...)`."""
    at = page.find(_DETAIL)
    if at < 0:
        return {}
    try:
        value, _ = json.JSONDecoder().raw_decode(page[at + len(_DETAIL) :].lstrip())
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _place(loc: Any) -> str:
    if not isinstance(loc, dict):
        return ""
    address = loc.get("Address") or {}
    state = (address.get("State") or {}).get("Code") or (address.get("State") or {}).get("Name")
    country = (address.get("Country") or {}).get("Code")
    country = _COUNTRY.get(str(country or ""), country)
    parts = [address.get("City"), state, country]
    place = ", ".join(str(p) for p in parts if p)
    return clean_location(
        place or str(loc.get("LocalizedName") or loc.get("LocalizedDescription") or "")
    )


def _salary(detail: dict[str, Any]) -> Salary | None:
    pay = detail.get("PayRange") or {}
    low, high = _decimal(pay.get("PayRangeMinimum")), _decimal(pay.get("PayRangeMaximum"))
    if low is None and high is None:
        return None
    low, high = low or high, high or low
    currency = detail.get("PayRangeCurrencyCode") or None
    raw = f"{low} - {high} {currency or ''}".strip()
    # UKG gives no period; it isn't guessed from the size of the numbers.
    return Salary(min=low, max=high, currency=currency, period=None, raw=raw)


def _decimal(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None
