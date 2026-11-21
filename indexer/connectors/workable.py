"""Workable career pages. See docs/connectors/workable.md."""

from __future__ import annotations

import html
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, ClassVar
from urllib.parse import quote, urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    employment_type,
    html_to_text,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

API = "https://apply.workable.com/api/v1/widget/accounts"
SITE = "https://apply.workable.com"
# Description parts in the widget's detailed rows, in reading order.
PARTS = (("description", None), ("requirements", "Requirements"), ("benefits", "Benefits"))
_RESERVED = {"j", "api", "careers-page", "static"}  # first path segments that aren't accounts


class WorkableConnector(PublicFeedConnector):
    platform: ClassVar[str] = "workable"
    name: ClassVar[str] = "Workable"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,  # not in the widget feed
        "employment_type": True,  # employment_type
        "remote": True,  # telecommuting: true means remote; false says nothing more
        "posted_at": True,  # published_on (a date)
        "requisition_id": True,  # code, when the employer sets one (rarely)
    }
    # Reported to rate-limit hard; each account is a single request anyway.
    transport = Transport(client="http", rate_per_host=0.5)
    has_detail = False  # `details=true` puts descriptions in the list

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.netloc.lower()
        segments = [s for s in parts.path.split("/") if s]
        account: str | None = None
        if host == "apply.workable.com" and segments:
            if segments[:4] == ["api", "v1", "widget", "accounts"] and len(segments) > 4:
                account = segments[4]
            elif segments[0].lower() not in _RESERVED:
                account = segments[0]
        elif host.endswith(".workable.com") and host.count(".") == 2:
            sub = host.split(".")[0]
            if sub not in {"apply", "www", "jobs", "help", "resources"}:
                account = sub  # legacy {account}.workable.com pages
        if not account:
            return None
        account = account.lower()
        return SourceRef(platform=self.platform, identifier=account, url=f"{SITE}/{quote(account)}")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """One request. The widget repeats a job once per location: rows are merged by
        shortcode, keeping every location."""
        url = f"{API}/{quote(source.identifier)}"
        try:
            body = await ctx.get_json(url, params={"details": "true"})
        except FetchError as exc:
            if exc.status == 404:
                raise SourceNotFound(f"no Workable account '{source.identifier}'") from exc
            raise IncompleteRun(f"widget request failed: {exc}") from exc
        rows = body.get("jobs") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise IncompleteRun("unexpected response shape: no jobs list")
        merged: dict[str, dict[str, Any]] = {}
        for row in rows:
            code = str(row.get("shortcode") or "")
            if not code:
                raise IncompleteRun("job without shortcode")
            places = [_place(row), *(_place(p) for p in row.get("locations") or [])]
            if code not in merged:
                merged[code] = {**row, "account_name": body.get("name"), "all_places": []}
            known = merged[code]["all_places"]
            known += [p for p in places if p and p not in known]
        for code, job in merged.items():
            yield RawJob(source=source, external_id=code, data=job)

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        description_html = _description_html(job)
        locations = unique_locations(job.get("all_places") or [])
        url = job.get("url") or job.get("shortlink") or f"{SITE}/j/{raw.external_id}"
        return JobRecord(
            external_id=raw.external_id,
            title=job.get("title") or "",
            company=job.get("account_name") or raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(job.get("application_url") or f"{url}/apply"),
            employment_type=employment_type(job.get("employment_type")),
            remote=RemoteStatus.REMOTE if job.get("telecommuting") is True else None,
            posted_at=_parse_date(job.get("published_on") or job.get("created_at")),
            requisition_id=(job.get("code") or None),
        )


def _place(item: dict[str, Any]) -> str:
    """'City, Region, Country' from a widget row or one of its `locations` entries."""
    if item.get("hidden"):
        return ""
    region = item.get("region") or item.get("state")
    parts = [(p or "").strip() for p in (item.get("city"), region, item.get("country"))]
    return clean_location(", ".join(p for p in parts if p))


def _description_html(job: dict[str, Any]) -> str:
    parts = []
    for key, heading in PARTS:
        text = (job.get(key) or "").strip()
        if not text or not html_to_text(text):
            continue
        parts.append(f"<h3>{html.escape(heading)}</h3>\n{text}" if heading else text)
    return "\n".join(parts)


def _parse_date(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
