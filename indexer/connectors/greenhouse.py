"""Greenhouse job boards. See docs/connectors/greenhouse.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    guess_period,
    html_to_text,
    mentions_remote,
    unescape_html,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus, Salary
from indexer.transport import FetchContext, FetchError

API = "https://boards-api.greenhouse.io/v1/boards"
BOARD_HOSTS = {"boards.greenhouse.io", "job-boards.greenhouse.io"}
_SLUG = re.compile(r"^[A-Za-z0-9_-]+$")


class GreenhouseConnector(PublicFeedConnector):
    platform: ClassVar[str] = "greenhouse"
    name: ClassVar[str] = "Greenhouse"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # only via the per-job endpoint, and only when the employer publishes it
        "employment_type": False,
        "remote": False,  # no field; inferred from location text
        "posted_at": True,
        "requisition_id": True,
    }
    transport = Transport(client="http", rate_per_host=2.0)
    has_detail = True

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        segments = [s for s in parts.path.split("/") if s]
        slug: str | None = None
        if host in BOARD_HOSTS:
            if segments[:1] == ["embed"]:
                slug = (parse_qs(parts.query).get("for") or [None])[0]
            elif segments:
                slug = segments[0]
        elif host == "boards-api.greenhouse.io" and segments[:2] == ["v1", "boards"]:
            slug = segments[2] if len(segments) > 2 else None
        if not slug or not _SLUG.match(slug):
            return None
        return SourceRef(
            platform=self.platform,
            identifier=slug.lower(),
            url=f"https://job-boards.greenhouse.io/{slug.lower()}",
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        url = f"{API}/{source.identifier}/jobs"
        try:
            payload = await ctx.get_json(url, params={"content": "true"})
        except FetchError as exc:
            if exc.status == 404:
                raise SourceNotFound(f"no Greenhouse board '{source.identifier}'") from exc
            raise
        jobs = payload.get("jobs")
        if not isinstance(jobs, list):
            raise IncompleteRun(f"unexpected response shape from {url}")
        total = (payload.get("meta") or {}).get("total")
        if total is not None and total != len(jobs):
            raise IncompleteRun(f"meta.total is {total} but {len(jobs)} jobs returned")
        for job in jobs:
            yield RawJob(source=source, external_id=str(job["id"]), data=job)

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        url = f"{API}/{raw.source.identifier}/jobs/{raw.external_id}"
        detail = await ctx.get_json(url, params={"pay_transparency": "true"})
        raw.detail = {"pay_input_ranges": detail.get("pay_input_ranges") or []}
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        description_html = unescape_html(job.get("content") or "")
        location_name = clean_location((job.get("location") or {}).get("name"))
        office_locations = [
            office.get("location") or office.get("name") for office in job.get("offices") or []
        ]
        locations = unique_locations([location_name, *office_locations])
        return JobRecord(
            external_id=raw.external_id,
            title=job.get("title") or "",
            company=job.get("company_name") or raw.source.company_name or "",
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=location_name or (locations[0] if locations else ""),
            locations=locations,
            source_url=f"https://job-boards.greenhouse.io/{raw.source.identifier}/jobs/{raw.external_id}",
            apply_url=canonical_url(job.get("absolute_url") or ""),
            salary=_salary((raw.detail or {}).get("pay_input_ranges") or []),
            # Greenhouse has no remote field; only say "remote" when a location says so.
            remote=RemoteStatus.REMOTE
            if mentions_remote(location_name, *office_locations)
            else None,
            posted_at=_parse_dt(job.get("first_published")),
            requisition_id=(job.get("requisition_id") or None),
        )


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _salary(ranges: list[dict[str, Any]]) -> Salary | None:
    """Collapse Greenhouse pay ranges (often one per location zone) into one min/max."""
    usable = [r for r in ranges if r.get("min_cents") is not None or r.get("max_cents") is not None]
    if not usable:
        return None
    currencies = {r.get("currency_type") for r in usable}
    raw_text = "; ".join(
        f"{r.get('title') or 'Range'}: {_money(r.get('min_cents'))}–{_money(r.get('max_cents'))} "
        f"{r.get('currency_type') or ''}".strip()
        for r in usable
    )
    if len(currencies) != 1:
        return Salary(raw=raw_text)  # mixed currencies: keep the text, don't invent a range
    mins = [Decimal(r["min_cents"]) / 100 for r in usable if r.get("min_cents") is not None]
    maxes = [Decimal(r["max_cents"]) / 100 for r in usable if r.get("max_cents") is not None]
    blurbs = " ".join(html_to_text(r.get("blurb") or "") for r in usable)
    titles = " ".join(r.get("title") or "" for r in usable)
    return Salary(
        min=min(mins) if mins else None,
        max=max(maxes) if maxes else None,
        currency=currencies.pop(),
        period=guess_period(titles, blurbs),
        raw=raw_text,
    )


def _money(cents: int | None) -> str:
    return "?" if cents is None else f"{Decimal(cents) / 100:,.0f}"
