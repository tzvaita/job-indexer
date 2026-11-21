"""Trakstar Hire (formerly Recruiterbox). See docs/connectors/trakstar.md."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any, ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.normalise import canonical_url, clean_location, employment_type, html_to_text
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

API = "https://jsapi.recruiterbox.com/v1/openings"
PAGE_SIZE = 100
_ACCOUNT = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
# Shown on job pages (with a 404) once an employer has left Trakstar Hire, while the
# feed goes on listing its openings.
LEFT_NOTICE = "no longer using Trakstar Hire"


class TrakstarConnector(PublicFeedConnector):
    platform: ClassVar[str] = "trakstar"
    name: ClassVar[str] = "Trakstar"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,
        "employment_type": True,  # position_type
        "remote": True,  # allows_remote (true only)
        "posted_at": False,  # neither the feed nor the job page has a date
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = False

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        account = None
        for suffix in (".hire.trakstar.com", ".recruiterbox.com"):
            if host.endswith(suffix) and host.count(".") == suffix.count("."):
                account = host[: -len(suffix)]
        if not account or account in {"www", "app", "jsapi", "api"} or not _ACCOUNT.match(account):
            return None
        return SourceRef(
            platform=self.platform,
            identifier=account,
            url=f"https://{account}.hire.trakstar.com/",
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Page by offset until `meta.total`; then make sure the account is still open."""
        offset, total = 0, None
        openings: list[dict[str, Any]] = []
        seen: set[str] = set()
        while total is None or offset < total:
            params = {"client_name": source.identifier, "limit": PAGE_SIZE, "offset": offset}
            try:
                body = await ctx.get_json(API, params=params)
            except FetchError as exc:
                if exc.status == 400 and offset == 0:  # {"client_name": "Invalid client name"}
                    raise SourceNotFound(f"no Trakstar account '{source.identifier}'") from exc
                raise IncompleteRun(f"page at offset={offset} failed: {exc}") from exc
            objects = body.get("objects") if isinstance(body, dict) else None
            meta = body.get("meta") if isinstance(body, dict) else None
            if not isinstance(objects, list) or not isinstance(meta, dict):
                raise IncompleteRun(f"unexpected response shape at offset={offset}")
            total = meta.get("total") if isinstance(meta.get("total"), int) else None
            for opening in objects:
                opening_id = str(opening.get("id") or "")
                if not opening_id:
                    raise IncompleteRun(f"opening without id at offset={offset}")
                if opening_id not in seen:
                    seen.add(opening_id)
                    openings.append(opening)
            if not objects or total is None:
                break
            offset += len(objects)
        if total is not None and len(seen) < total:
            raise IncompleteRun(f"got {len(seen)} openings, the API reported {total}")
        if openings:
            await _check_account_open(source, openings[0], ctx)
        for opening in openings:
            yield RawJob(source=source, external_id=str(opening["id"]), data=opening)

    def normalise(self, raw: RawJob) -> JobRecord:
        opening = raw.data
        loc = opening.get("location") or {}
        location = clean_location(
            ", ".join(p for p in (loc.get("city"), loc.get("state"), loc.get("country")) if p)
        )
        remote = RemoteStatus.REMOTE if opening.get("allows_remote") is True else None
        if not location and remote:
            location = "Remote"
        description_html = opening.get("description") or ""
        url = opening.get("hosted_url") or (
            f"https://{raw.source.identifier}.hire.trakstar.com/jobs/{raw.external_id}/"
        )
        return JobRecord(
            external_id=raw.external_id,
            title=(opening.get("title") or "").strip(),
            company=raw.source.company_name or opening.get("client_name") or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=location,
            locations=[location] if location else [],
            source_url=url,
            apply_url=canonical_url(url),  # the form is on the job page
            employment_type=employment_type(opening.get("position_type")),
            remote=remote,
        )


async def _check_account_open(
    source: SourceRef, opening: dict[str, Any], ctx: FetchContext
) -> None:
    """One job page per run. A 404 carrying the "left Trakstar" notice means the feed is
    showing a closed account's leftovers, so the source is treated as gone. A 404 without
    it is one removed posting on an open account."""
    url = opening.get("hosted_url")
    if not url:
        return
    try:
        response = await ctx.get(url, allow=frozenset({404}))
    except FetchError as exc:
        raise IncompleteRun(f"could not confirm the account is open: {exc}") from exc
    if response.status_code == 404 and LEFT_NOTICE in response.text:
        raise SourceNotFound(f"Trakstar account '{source.identifier}' no longer uses Trakstar Hire")
