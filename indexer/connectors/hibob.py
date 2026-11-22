"""HiBob career pages ({company}.careers.hibob.com). See docs/connectors/hibob.md."""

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
    guess_period,
    html_to_text,
    jsonld,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus, Salary
from indexer.transport import FetchContext, FetchError

_COMPANY = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_WORKSPACE = {
    "remote": RemoteStatus.REMOTE,
    "hybrid": RemoteStatus.HYBRID,
    "on_site": RemoteStatus.ONSITE,
}
_SECTIONS = (("description", None), ("responsibilities", "Responsibilities"),
             ("requirements", "Requirements"), ("benefits", "Benefits"))  # fmt: skip


def _base(company: str) -> str:
    if not _COMPANY.match(company):
        raise IncompleteRun(f"'{company}' is not a HiBob company name")
    return f"https://{company}.careers.hibob.com"


class HiBobConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "hibob"
    name: ClassVar[str] = "HiBob"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # payTransparency fields, when the employer fills them
        "employment_type": True,  # employmentType
        "remote": True,  # workspaceType
        "posted_at": True,  # publishedAt
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = False  # the job-ad list carries each ad's full text

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(".careers.hibob.com") or host.count(".") != 3:
            return None
        company = host.split(".")[0]
        if not _COMPANY.match(company):
            return None
        return SourceRef(platform=self.platform, identifier=company, url=f"{_base(company)}/jobs")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """`GET /api/job-ad` with the `companyIdentifier` header the careers page sends:
        every published ad with its text."""
        company = source.identifier.lower()
        base = _base(company)
        try:
            body = await ctx.get_json(f"{base}/api/job-ad", headers={"companyIdentifier": company})
        except FetchError as exc:
            if exc.status in (401, 403, 404):
                raise SourceNotFound(f"no HiBob careers page '{company}'") from exc
            raise IncompleteRun(f"job ads failed: {exc}") from exc
        ads = (body or {}).get("jobAdDetails")
        if not isinstance(ads, list):
            raise IncompleteRun("response without jobAdDetails")
        for ad in ads:
            job_id = str(ad.get("id") or "")
            if not job_id:
                raise IncompleteRun("job ad without id")
            yield RawJob(source=source, external_id=job_id, data=ad)

    def normalise(self, raw: RawJob) -> JobRecord:
        ad = raw.data
        parts = []
        for key, heading in _SECTIONS:
            html = str(ad.get(key) or "").strip()
            if html:
                parts.append(f"<h3>{heading}</h3>{html}" if heading else html)
        description_html = "\n".join(parts)
        places = [", ".join(str(p) for p in (ad.get("site"), ad.get("country")) if p)]
        places += [_posting_place(p) for p in ad.get("postingLocations") or []]
        locations = unique_locations(clean_location(p) for p in places if p)
        if ad.get("hideLocationInformation"):
            locations = [ad["country"]] if ad.get("country") else locations
        remote = _WORKSPACE.get(str(ad.get("workspaceTypeId") or "").lower())
        url = f"{_base(raw.source.identifier.lower())}/jobs/{raw.external_id}"
        return JobRecord(
            external_id=raw.external_id,
            title=(ad.get("title") or "").strip(),
            # The ads don't name the employer; it comes from the source row.
            company=raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),
            salary=_salary(ad),
            employment_type=employment_type(ad.get("employmentType")),
            remote=remote,
            posted_at=jsonld.parse_date(ad.get("publishedAt")),
        )


def _posting_place(value: Any) -> str:
    if isinstance(value, dict):
        return ", ".join(str(value.get(k)) for k in ("city", "site", "country") if value.get(k))
    return str(value or "")


def _salary(ad: dict[str, Any]) -> Salary | None:
    low, high = (
        _amount(ad.get("payTransparencyMinSalary")),
        _amount(ad.get("payTransparencyMaxSalary")),
    )
    if low is None and high is None:
        return None
    currency = ad.get("payTransparencySalaryCurrency") or None
    period_text = str(ad.get("payTransparencySalaryPayPeriod") or "")
    raw = f"{low or ''} - {high or ''} {currency or ''} {period_text}".strip()
    return Salary(
        min=low or high,
        max=high or low,
        currency=currency if currency and len(currency) == 3 else None,
        period=guess_period(period_text) if period_text else None,
        raw=raw,
    )


def _amount(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "", 0) else None
    except InvalidOperation:
        return None
