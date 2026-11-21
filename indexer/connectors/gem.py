"""Gem job boards. See docs/connectors/gem.md.

Jobs come from the GraphQL batch endpoint Gem's own board pages use: one list query
per board, one detail query per new or changed job.
"""

from __future__ import annotations

import html
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, ClassVar
from urllib.parse import quote, urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceRef, Transport
from indexer.connectors.families.hidden_json import HiddenJsonConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    employment_type,
    html_to_text,
    parse_salary_text,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

SITE = "https://jobs.gem.com"
GRAPHQL = f"{SITE}/api/public/graphql/batch"
_BOARD = re.compile(r"^[a-z0-9][a-z0-9-]*$")
LIST_QUERY = """
query JobBoardList($boardId: String!) {
  oatsExternalJobPostings(boardId: $boardId) {
    jobPostings {
      id extId title
      locations { name city isoCountry isRemote }
      job { locationType employmentType }
    }
  }
}
"""
DETAIL_QUERY = """
query ExternalJobPostingQuery($boardId: String!, $extId: String!) {
  oatsExternalJobPosting(boardId: $boardId, extId: $extId) {
    id title descriptionHtml extId firstPublishedTsSec compensationHtml
    locations { name city isoCountry isRemote }
    job { locationType employmentType requisitionId }
  }
}
"""
_WORKPLACE = {
    "REMOTE": RemoteStatus.REMOTE,
    "HYBRID": RemoteStatus.HYBRID,
    "IN_OFFICE": RemoteStatus.ONSITE,
}


class GemConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "gem"
    name: ClassVar[str] = "Gem.com"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # compensationHtml, parsed from text
        "employment_type": True,
        "remote": True,  # job.locationType
        "posted_at": True,  # firstPublishedTsSec
        "requisition_id": True,
    }
    # One host for every board, and an internal API: stay gentle.
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = True

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        segments = [s for s in parts.path.split("/") if s]
        if parts.netloc.lower() != "jobs.gem.com" or not segments:
            return None
        board = segments[0].lower()
        if board == "api" or not _BOARD.match(board):
            return None
        return SourceRef(platform=self.platform, identifier=board, url=f"{SITE}/{board}")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """One query lists the board. An unknown board answers like an empty one."""
        op = {"operationName": "JobBoardList", "variables": {"boardId": source.identifier}}
        body = await _query(ctx, {**op, "query": LIST_QUERY}, "job list")
        board = body.get("oatsExternalJobPostings") or {}
        postings = board.get("jobPostings")
        if not isinstance(postings, list):
            raise IncompleteRun("unexpected response shape: no jobPostings")
        for posting in postings:
            posting_id = str(posting.get("id") or "")
            if not posting_id or not posting.get("extId"):
                raise IncompleteRun("posting without id")
            yield RawJob(source=source, external_id=posting_id, data=posting)

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        variables = {"boardId": raw.source.identifier, "extId": raw.data["extId"]}
        op = {"operationName": "ExternalJobPostingQuery", "variables": variables}
        try:
            body = await _query(ctx, {**op, "query": DETAIL_QUERY}, "job detail")
        except IncompleteRun as exc:  # a failed detail is a fetch failure: the run is partial
            raise FetchError(GRAPHQL, None, str(exc)) from exc
        raw.detail = body.get("oatsExternalJobPosting") or {}
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        posting = raw.data
        detail = raw.detail or {}
        job = {**(posting.get("job") or {}), **(detail.get("job") or {})}
        places = detail.get("locations") or posting.get("locations") or []
        locations = unique_locations(_place(p) for p in places)
        compensation = html_to_text(detail.get("compensationHtml") or "")
        description_html = _description_html(detail)
        url = f"{SITE}/{quote(raw.source.identifier)}/{posting['extId']}"
        country = {(p.get("isoCountry") or "").upper() for p in places}
        return JobRecord(
            external_id=raw.external_id,
            title=(detail.get("title") or posting.get("title") or "").strip(),
            # The API has no company name; boards may list several (investor boards
            # put the portfolio company in the title).
            company=raw.source.company_name or raw.source.identifier,
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),  # the form is on the job page
            salary=parse_salary_text(
                re.sub(r"^\s*compensation\s*", "", compensation, flags=re.IGNORECASE),
                dollar_currency="USD" if country == {"USA"} else None,
            ),
            employment_type=employment_type(job.get("employmentType")),
            remote=_WORKPLACE.get((job.get("locationType") or "").upper()),
            posted_at=_from_seconds(detail.get("firstPublishedTsSec")),
            requisition_id=(job.get("requisitionId") or None),
        )


async def _query(ctx: FetchContext, operation: dict[str, Any], what: str) -> dict[str, Any]:
    try:
        answer = await ctx.post_json(GRAPHQL, [operation])
    except FetchError as exc:
        raise IncompleteRun(f"{what} failed: {exc}") from exc
    if not isinstance(answer, list) or not answer or not isinstance(answer[0], dict):
        raise IncompleteRun(f"{what}: unexpected response shape")
    if answer[0].get("errors"):
        raise IncompleteRun(f"{what}: GraphQL errors {answer[0]['errors']}")
    return answer[0].get("data") or {}


def _place(place: dict[str, Any]) -> str:
    name = (place.get("city") or place.get("name") or "").strip()
    country = (place.get("isoCountry") or "").strip()
    return clean_location(", ".join(p for p in (name, country) if p))


def _description_html(detail: dict[str, Any]) -> str:
    parts = [(detail.get("descriptionHtml") or "").strip()]
    compensation = (detail.get("compensationHtml") or "").strip()
    if compensation and html_to_text(compensation):
        if "<h" not in compensation[:10].lower():
            compensation = f"<h3>{html.escape('Compensation')}</h3>\n{compensation}"
        parts.append(compensation)
    return "\n".join(p for p in parts if p)


def _from_seconds(value: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value), tz=UTC)
    except (TypeError, ValueError):
        return None
