"""ADP Workforce Now career centres. See docs/connectors/adp.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlencode, urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.hidden_json import HiddenJsonConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    employment_type,
    guess_period,
    html_to_text,
    jsonld,
    mentions_remote,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus, Salary
from indexer.transport import FetchContext, FetchError

SITE = "https://workforcenow.adp.com"
CAREERS = f"{SITE}/mascsr/default/mdf/recruitment/recruitment.html"
API = f"{SITE}/mascsr/default/careercenter/public/events/staffing/v1/job-requisitions"
_CID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_CC_ID = re.compile(r"^[0-9A-Za-z_]+$")
PAGE_SIZE = 100
MAX_PAGES = 200
# Employers type some ranges backwards (68000 to 65000); bounds further apart than this
# usually mix two pay periods (60000 to 28.85), so those aren't swapped.
SWAP_RATIO = 2


def _parts(identifier: str) -> tuple[str, str]:
    cid, _, cc_id = identifier.partition("/")
    if not _CID.match(cid) or not _CC_ID.match(cc_id):
        raise IncompleteRun(f"identifier must be cid/ccId, got '{identifier}'")
    return cid, cc_id


class AdpConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "adp"
    name: ClassVar[str] = "ADP Workforce Now"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # payGradeRange, when published
        "employment_type": True,  # workLevelCode
        "remote": False,  # only when the place says so
        "posted_at": True,  # postDate
        "requisition_id": True,  # clientRequisitionID
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True  # the description comes from the requisition resource

    def detect(self, url: str) -> SourceRef | None:
        """`workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html?cid=&ccId=`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        if parts.netloc.lower() != "workforcenow.adp.com":
            return None
        query = {k.lower(): v[0] for k, v in parse_qs(parts.query).items()}
        cid, cc_id = query.get("cid", "").lower(), query.get("ccid", "")
        if not _CID.match(cid) or not _CC_ID.match(cc_id):
            return None
        return SourceRef(
            platform=self.platform,
            identifier=f"{cid}/{cc_id}",
            url=f"{CAREERS}?{urlencode({'cid': cid, 'ccId': cc_id, 'lang': 'en_US'})}",
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Requisitions 100 a page (`$top`, `$skip`) until `meta.totalNumber` are served."""
        cid, cc_id = _parts(source.identifier)
        seen: set[str] = set()
        rows, total = 0, None
        for page in range(MAX_PAGES):
            params = {
                "cid": cid,
                "ccId": cc_id,
                "lang": "en_US",
                "locale": "en_US",
                "$top": PAGE_SIZE,
                # Some centres serve fewer than asked (20); skip what was served.
                "$skip": rows,
            }
            try:
                body = await ctx.get_json(API, params=params)
            except FetchError as exc:
                if page == 0 and exc.status in (404, 410):
                    raise SourceNotFound(f"no ADP career centre {source.identifier}") from exc
                raise IncompleteRun(f"requisitions page {page} failed: {exc}") from exc
            reqs = (body or {}).get("jobRequisitions")
            if not isinstance(reqs, list):
                raise IncompleteRun(f"requisitions page {page} had no list")
            if total is None:
                total = int(((body or {}).get("meta") or {}).get("totalNumber") or 0)
            rows += len(reqs)
            for req in reqs:
                job_id = str(req.get("itemID") or "")
                if not job_id:
                    raise IncompleteRun("requisition without itemID")
                if _flag(req, "InternalPostingFlag"):
                    continue  # internal postings aren't public
                if job_id not in seen:
                    seen.add(job_id)
                    yield RawJob(source=source, external_id=job_id, data=req)
            if not reqs or rows >= total:
                break
        if rows < (total or 0):
            raise IncompleteRun(f"served {rows} of {total} requisitions")

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        cid, cc_id = _parts(raw.source.identifier)
        body = await ctx.get_json(
            f"{API}/{raw.external_id}",
            params={"cid": cid, "ccId": cc_id, "lang": "en_US", "locale": "en_US"},
        )
        raw.detail = {"description": (body or {}).get("requisitionDescription")}
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        detail = raw.detail or {}
        cid, cc_id = _parts(raw.source.identifier)
        locations = unique_locations(_place(loc) for loc in job.get("requisitionLocations") or [])
        url = f"{CAREERS}?" + urlencode(
            {"cid": cid, "ccId": cc_id, "lang": "en_US", "jobId": raw.external_id, "source": "CC2"}
        )
        description_html = str(detail.get("description") or "")
        level = (job.get("workLevelCode") or {}).get("shortName")
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("requisitionTitle") or "").strip(),
            # The career centre doesn't name the employer; it comes from the source row.
            company=raw.source.company_name or cid,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),  # applications start on the job page
            salary=_salary(job),
            employment_type=employment_type(level),
            remote=RemoteStatus.REMOTE if mentions_remote(*locations) else None,
            posted_at=jsonld.parse_date(job.get("postDate") or _date_field(job, "PostingDate")),
            requisition_id=str(job.get("clientRequisitionID") or "") or None,
        )


def _fields(job: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return ((job.get("customFieldGroup") or {}).get(kind)) or []


def _flag(job: dict[str, Any], name: str) -> bool:
    return any(
        f.get("nameCode", {}).get("codeValue") == name and f.get("indicatorValue") is True
        for f in _fields(job, "indicatorFields")
    )


def _date_field(job: dict[str, Any], name: str) -> str | None:
    for field in _fields(job, "dateFields"):
        if field.get("nameCode", {}).get("codeValue") == name:
            return field.get("dateValue")
    return None


def _place(loc: dict[str, Any]) -> str:
    """'Towson, MD, US' from the location's short name, else its address."""
    name = str((loc.get("nameCode") or {}).get("shortName") or "").strip()
    if name:
        return clean_location(name)
    address = loc.get("address") or {}
    state = (address.get("countrySubdivisionLevel1") or {}).get("codeValue")
    parts = [address.get("cityName"), state, address.get("countryCode")]
    return clean_location(", ".join(str(p) for p in parts if p))


def _salary(job: dict[str, Any]) -> Salary | None:
    pay = job.get("payGradeRange") or {}
    low = _amount((pay.get("minimumRate") or {}).get("amountValue"))
    high = _amount((pay.get("maximumRate") or {}).get("amountValue"))
    if low is None and high is None:
        return None
    if low is not None and high is not None and low > high and low <= high * SWAP_RATIO:
        low, high = high, low
    low, high = low if low is not None else high, high if high is not None else low
    currency = (pay.get("minimumRate") or pay.get("maximumRate") or {}).get("currencyCode")
    kind = next(
        (
            f.get("shortName")
            for f in _fields(job, "codeFields")
            if f.get("nameCode", {}).get("codeValue") == "SalaryType"
        ),
        None,
    )
    period = guess_period(kind) if kind else None
    raw = f"{low} - {high} {currency or ''} {kind or ''}".strip()
    return Salary(min=low, max=high, currency=currency or None, period=period, raw=raw)


def _amount(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "", 0) else None
    except InvalidOperation:
        return None
