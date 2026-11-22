"""Comeet career pages (comeet.com/jobs/{company}/{uid}). See docs/connectors/comeet.md."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any, ClassVar
from urllib.parse import urlsplit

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

SITE = "https://www.comeet.com/jobs"
_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_UID = re.compile(r"^[0-9A-F]{2}\.[0-9A-F]{3}$", re.I)
_DATA = re.compile(r"COMPANY_POSITIONS_DATA\s*=\s*(\[.*?\]);\s*\n", re.S)
_WORKPLACE = {
    "remote": RemoteStatus.REMOTE,
    "hybrid": RemoteStatus.HYBRID,
    "on-site": RemoteStatus.ONSITE,
}


def _parts(identifier: str) -> tuple[str, str]:
    name, _, uid = identifier.partition("/")
    if not _NAME.match(name) or not _UID.match(uid):
        raise IncompleteRun(f"identifier must be company/uid, got '{identifier}'")
    return name, uid.upper()


class ComeetConnector(PublicFeedConnector):
    platform: ClassVar[str] = "comeet"
    name: ClassVar[str] = "Comeet"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,
        "employment_type": True,  # employment_type
        "remote": True,  # workplace_type
        "posted_at": False,  # only time_updated, which isn't the posting date
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = False  # the careers page carries every position with its text

    def detect(self, url: str) -> SourceRef | None:
        """`www.comeet.com/jobs/{company}/{uid}`; the identifier is `company/uid`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        if parts.netloc.lower() not in ("www.comeet.com", "comeet.com", "www.comeet.co"):
            return None
        segments = [s for s in parts.path.split("/") if s]
        if len(segments) < 3 or segments[0] != "jobs":
            return None
        name, uid = segments[1].lower(), segments[2].upper()
        if not _NAME.match(name) or not _UID.match(uid):
            return None
        return SourceRef(
            platform=self.platform, identifier=f"{name}/{uid}", url=f"{SITE}/{name}/{uid}"
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The careers page embeds every position as `COMPANY_POSITIONS_DATA` JSON."""
        name, uid = _parts(source.identifier)
        try:
            response = await ctx.get(f"{SITE}/{name}/{uid}")
        except FetchError as exc:
            if exc.status in (404, 410):
                raise SourceNotFound(f"no Comeet careers page {source.identifier}") from exc
            raise IncompleteRun(f"careers page failed: {exc}") from exc
        found = _DATA.search(response.text)
        if not found:
            raise IncompleteRun("careers page without its positions data")
        try:
            positions = json.loads(found.group(1))
        except ValueError as exc:
            raise IncompleteRun("positions data is not JSON") from exc
        for position in positions:
            job_id = str(position.get("uid") or "")
            if not job_id:
                raise IncompleteRun("position without uid")
            if position.get("is_internal"):
                continue
            yield RawJob(source=source, external_id=job_id, data=position)

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        details = ((job.get("custom_fields") or {}).get("details")) or []
        parts = []
        for detail in details:
            value = str(detail.get("value") or "").strip()
            if value:
                title = str(detail.get("name") or "").strip()
                parts.append(value if title in ("", "Description") else f"<h3>{title}</h3>{value}")
        description_html = "\n".join(parts)
        locations = unique_locations([_place(job.get("location") or {})])
        remote = _WORKPLACE.get(str(job.get("workplace_type") or "").lower())
        if remote is None and (job.get("location") or {}).get("is_remote"):
            remote = RemoteStatus.REMOTE
        name, uid = _parts(raw.source.identifier)
        url = str(job.get("url_active_page") or job.get("url_comeet_hosted_page") or "")
        url = url or f"{SITE}/{name}/{uid}/{raw.external_id}"
        return JobRecord(
            external_id=raw.external_id,
            title=(job.get("name") or "").strip(),
            company=job.get("company_name") or raw.source.company_name or name,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),  # applications start on the position page
            employment_type=employment_type(job.get("employment_type")),
            remote=remote,
        )


def _place(loc: dict[str, Any]) -> str:
    """City, state, country; the location's own name ("Poland") when that's all there is."""
    parts = [loc.get("city"), loc.get("state"), loc.get("country")]
    place = ", ".join(str(p) for p in parts if p)
    return clean_location(place or str(loc.get("name") or ""))
