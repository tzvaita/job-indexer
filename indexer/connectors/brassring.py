"""BrassRing (Kenexa / Infinite) career sites (sjobs.brassring.com). See
docs/connectors/brassring.md."""

from __future__ import annotations

import html
import json
import re
from collections.abc import AsyncIterator
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlencode, urlsplit

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.hidden_json import HiddenJsonConnector
from indexer.normalise import (
    canonical_url,
    clean_location,
    html_to_text,
    mentions_remote,
    parse_salary_text,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

SITE = "https://sjobs.brassring.com"
HOME = f"{SITE}/TGnewUI/Search/Home/Home"
SEARCH = f"{SITE}/TgNewUI/Search/Ajax/MatchedJobs"
_IDS = re.compile(r"^(\d+)/(\d+)$")
_TOKEN = re.compile(r'name="__RequestVerificationToken" type="hidden" value="([^"]+)"')
_COOKIE = re.compile(r'id="CookieValue"[^>]*value="([^"]*)"')
_SOLR = re.compile(r'"KeywordCustomSolrFields":"([^"]*)"')
_FIELDS = re.compile(r'"JobFieldsToDisplay":(\{.*?\})')
# "Procurement Specialist - Cranberry, PA": a place after the last " - " in the title.
_TITLE_PLACE = re.compile(r"\s[-–]\s([^-–]+,\s*[A-Z]{2})\s*$")
MAX_PAGES = 400


def _parts(identifier: str) -> tuple[str, str]:
    found = _IDS.match(identifier)
    if not found:
        raise IncompleteRun(f"identifier must be partnerid/siteid, got '{identifier}'")
    return found.group(1), found.group(2)


class BrassRingConnector(HiddenJsonConnector):
    platform: ClassVar[str] = "brassring"
    name: ClassVar[str] = "BrassRing"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": True,  # a pay field in the job's details, on some sites
        "employment_type": False,
        "remote": False,  # only when the place says so
        "posted_at": False,  # only a last-updated date
        "requisition_id": True,  # reqid
    }
    transport = Transport(client="http", rate_per_host=1.0)
    # The search carries a job's text on some sites, not on others (Westat), and its place
    # on some only; the job's details fill both, and name the employer.
    has_detail = True

    def __init__(self) -> None:
        # The search page's request token and referrer, per source, for this process.
        self._sessions: dict[str, tuple[str, str]] = {}

    def detect(self, url: str) -> SourceRef | None:
        """`sjobs.brassring.com/TGnewUI/Search/Home/Home?partnerid=…&siteid=…`."""
        parts = urlsplit(url if "://" in url else f"https://{url}")
        if parts.netloc.lower() != "sjobs.brassring.com":
            return None
        query = {k.lower(): v[0] for k, v in parse_qs(parts.query).items()}
        partner, site = query.get("partnerid", ""), query.get("siteid", "")
        if not partner.isdigit() or not site.isdigit():
            return None
        identifier = f"{partner}/{site}"
        return SourceRef(
            platform=self.platform, identifier=identifier, url=_home_url(partner, site)
        )

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The search page gives a request token, an anonymous session value and the site's
        settings; the site's own search (`MatchedJobs`, 50 a page) is then paged until its
        `JobsCount` rows are served."""
        partner, site = _parts(source.identifier)
        try:
            home = await ctx.get(HOME, params={"partnerid": partner, "siteid": site})
        except FetchError as exc:
            if exc.status in (404, 410):
                raise SourceNotFound(f"no BrassRing site {source.identifier}") from exc
            raise IncompleteRun(f"search page failed: {exc}") from exc
        token, cookie = _TOKEN.search(home.text), _COOKIE.search(home.text)
        if not token or not cookie:
            raise SourceNotFound(f"BrassRing site {source.identifier} offers no search")
        self._sessions[source.identifier] = (token.group(1), str(home.url))
        settings = html.unescape(home.text)
        solr = _SOLR.search(settings)
        fields = _FIELDS.search(settings)
        try:
            display = json.loads(fields.group(1)) if fields else {}
        except ValueError:
            display = {}
        seen: set[str] = set()
        served, total = 0, None
        for page in range(1, MAX_PAGES + 1):
            payload = {
                "PartnerId": partner,
                "SiteId": site,
                "Keyword": "",
                "Location": "",
                "KeywordCustomSolrFields": solr.group(1) if solr else "",
                "LocationCustomSolrFields": "",
                "Latitude": 0,
                "Longitude": 0,
                "FacetFilterFields": {"Facet": []},
                "PowerSearchOptions": {"PowerSearchOption": []},
                "SortType": "LastUpdated",
                "PageNumber": page,
                "EncryptedSessionValue": cookie.group(1),
            }
            try:
                body = await ctx.post_json(
                    SEARCH,
                    payload,
                    headers={
                        "RFT": token.group(1),
                        "X-Requested-With": "XMLHttpRequest",
                        "Referer": str(home.url),
                    },
                )
            except FetchError as exc:
                raise IncompleteRun(f"search page {page} failed: {exc}") from exc
            if total is None:
                total = int((body or {}).get("JobsCount") or 0)
            jobs = (((body or {}).get("Jobs")) or {}).get("Job") or []
            served += len(jobs)
            for job in jobs:
                answers = {
                    q.get("QuestionName"): q.get("Value") for q in job.get("Questions") or []
                }
                job_id = str(answers.get("reqid") or "")
                if not job_id:
                    raise IncompleteRun("job without reqid")
                if job_id not in seen:
                    seen.add(job_id)
                    yield RawJob(
                        source=source,
                        external_id=job_id,
                        data={"answers": answers, "link": job.get("Link"), "display": display},
                    )
            if not jobs or served >= total:
                break
        if served < (total or 0):
            raise IncompleteRun(f"served {served} of {total} jobs")

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        partner, site = _parts(raw.source.identifier)
        session = self._sessions.get(raw.source.identifier)
        if session is None:  # a run that starts at the details (shouldn't happen)
            home = await ctx.get(HOME, params={"partnerid": partner, "siteid": site})
            token = _TOKEN.search(home.text)
            session = (token.group(1) if token else "", str(home.url))
        job_site = str((raw.data.get("answers") or {}).get("siteid") or site)
        body = await ctx.post_json(
            f"{SITE}/TgNewUI/Search/Ajax/JobDetails",
            {
                "partnerId": partner,
                "siteId": site,
                "jobid": raw.external_id,
                "configMode": "",
                "jobSiteId": job_site,
                "turnOffHttps": False,
            },  # fmt: skip
            headers={
                "RFT": session[0],
                "X-Requested-With": "XMLHttpRequest",
                "Referer": session[1],
            },
        )
        service = (body or {}).get("ServiceResponse") or {}
        questions = ((service.get("Jobdetails") or {}).get("JobDetailQuestions")) or []
        raw.detail = {
            "zones": {
                q.get("VerityZone"): q.get("AnswerValue") for q in questions if q.get("VerityZone")
            },
            "labels": {
                q.get("QuestionName"): q.get("AnswerValue")
                for q in questions
                if q.get("QuestionName")
            },
            "employer": service.get("partnername"),
        }
        return raw

    def normalise(self, raw: RawJob) -> JobRecord:
        detail = raw.detail or {}
        zones: dict[str, Any] = detail.get("zones") or {}
        labels: dict[str, Any] = detail.get("labels") or {}
        answers: dict[str, Any] = {**zones, **(raw.data.get("answers") or {})}
        display = raw.data.get("display") or {}
        title_field = display.get("JobTitle") or "jobtitle"
        title = html_to_text(str(answers.get(title_field) or answers.get("jobtitle") or "")).strip()
        place = str(answers.get("location") or "").strip()
        if not place:  # a labelled field naming the place ("Job Location", "City/State")
            place = next(
                (
                    str(v).strip()
                    for k, v in labels.items()
                    if v and re.search(r"locat|city", k, re.I)
                ),
                "",
            )
        if not place:
            found = _TITLE_PLACE.search(title)
            place = found.group(1) if found else ""
        locations = unique_locations([clean_location(place)]) if place else []
        partner, site = _parts(raw.source.identifier)
        url = str(raw.data.get("link") or "") or _job_url(partner, site, raw.external_id)
        description_html = str(
            answers.get(display.get("Summary") or "jobdescription")
            or answers.get("jobdescription")
            or ""
        )
        pay = next(
            (str(v) for k, v in labels.items() if v and re.search(r"pay|salary|wage", k, re.I)),
            None,
        )
        return JobRecord(
            external_id=raw.external_id,
            title=title,
            # The search doesn't name the employer; it comes from the source row.
            company=detail.get("employer") or raw.source.company_name or f"BrassRing {partner}",
            description_html=description_html,
            description_text=html_to_text(description_html),
            location=locations[0] if locations else "",
            locations=locations,
            source_url=url,
            apply_url=canonical_url(url),
            salary=parse_salary_text(html_to_text(pay)) if pay else None,
            remote=RemoteStatus.REMOTE if mentions_remote(*locations) else None,
            requisition_id=raw.external_id,
        )


def _home_url(partner: str, site: str) -> str:
    return f"{HOME}?{urlencode({'partnerid': partner, 'siteid': site})}"


def _job_url(partner: str, site: str, job_id: str) -> str:
    query = urlencode(
        {"partnerid": partner, "siteid": site, "PageType": "JobDetails", "jobid": job_id}
    )
    return f"{SITE}/TGnewUI/Search/home/HomeWithPreLoad?{query}"
