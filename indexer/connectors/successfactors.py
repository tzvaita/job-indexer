"""SAP SuccessFactors Recruiting Marketing career sites. See docs/connectors/successfactors.md."""

from __future__ import annotations

import html
import re
from collections.abc import AsyncIterator
from typing import ClassVar
from urllib.parse import urlsplit

from parsel import Selector

from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef, Transport
from indexer.connectors.families.public_feed import PublicFeedConnector
from indexer.dedupe import shingles, similarity
from indexer.normalise import (
    canonical_url,
    clean_location,
    html_to_text,
    mentions_remote,
    unique_locations,
)
from indexer.records import JobRecord, RemoteStatus
from indexer.transport import FetchContext, FetchError

_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
# A site posting one job in several locales lists one copy per locale, each with its own
# id and often the very same text. Same title and place and text this alike makes a group
# suspect; the job pages' language then tells copies from twin openings.
LOCALE_COPY_SIMILARITY = 0.8
# Posting ids end in a two-digit tenant suffix (…55, …66, …00) and count up in hundreds.
ID_STEP = 100
_LOCALE_LINK = re.compile(r"[?&]locale=([a-z]{2}_[A-Z]{2})")


class SuccessFactorsConnector(PublicFeedConnector):
    platform: ClassVar[str] = "successfactors"
    name: ClassVar[str] = "SAP SuccessFactors"
    kind = "ats"
    provides: ClassVar[dict[str, bool]] = {
        "salary": False,
        "employment_type": False,
        "remote": False,  # only when the location says so
        "posted_at": False,  # the feed has an expiry date but no posting date
        "requisition_id": False,
    }
    transport = Transport(client="http", rate_per_host=1.0)
    has_detail = False  # the feed carries the full description

    def detect(self, url: str) -> SourceRef | None:
        """`{company}.jobs2web.com` or `{company}.jobs.hr.cloud.sap`. Most sites run on the
        employer's own domain (jobs.ferrari.com), which a URL alone can't tell apart; those
        are added by host."""
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        sap_hosted = host.endswith(".jobs2web.com") and host.count(".") == 2
        sap_hosted |= host.endswith(".jobs.hr.cloud.sap") and host.count(".") == 4
        if not sap_hosted:
            return None
        return SourceRef(platform=self.platform, identifier=host, url=f"https://{host}/")

    async def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """The site's RSS feed at `/sitemal.xml` (SAP's spelling) lists every job."""
        host = source.identifier.lower()
        if "." not in host:
            host = f"{host}.jobs2web.com"  # employer lists give bare jobs2web names
        if not _HOST.match(host):
            raise IncompleteRun(f"'{source.identifier}' is not a host name")
        try:
            response = await ctx.get(f"https://{host}/sitemal.xml")
        except FetchError as exc:
            if exc.status in (404, 410):
                raise SourceNotFound(f"no SuccessFactors site at {host}") from exc
            raise IncompleteRun(f"feed failed: {exc}") from exc
        if "/deactivated-site" in str(response.url):
            raise SourceNotFound(f"SuccessFactors site {host} is deactivated")
        feed = Selector(text=response.text, type="xml")
        feed.remove_namespaces()
        if not feed.xpath("/rss/channel"):
            raise IncompleteRun("response is not an RSS feed")
        items = []
        for item in feed.xpath("/rss/channel/item"):
            job_id = (
                item.xpath("normalize-space(id)").get() or item.xpath("normalize-space(guid)").get()
            )
            if not job_id:
                raise IncompleteRun("item without an id")
            # The description is HTML escaped twice: once for XML, once more inside it.
            body = html.unescape(item.xpath("string(description)").get() or "").strip()
            items.append(
                {
                    "id": job_id,
                    "title": item.xpath("normalize-space(title)").get() or "",
                    "link": item.xpath("normalize-space(link)").get() or "",
                    "description_html": body,
                    "employer": item.xpath("normalize-space(employer)").get() or "",
                    "location": item.xpath("normalize-space(location)").get() or "",
                    "expires": item.xpath("normalize-space(expiration_date)").get() or "",
                }
            )
        for job in collapse_locale_copies(items, await page_locales(items, ctx)):
            yield RawJob(source=source, external_id=job["id"], data=job)

    def normalise(self, raw: RawJob) -> JobRecord:
        job = raw.data
        location = clean_location(job.get("location") or "")
        locations = unique_locations([location]) if location else []
        link = job.get("link") or ""
        return JobRecord(
            external_id=raw.external_id,
            title=_strip_place(job.get("title") or "", job.get("location") or ""),
            company=job.get("employer") or raw.source.company_name or raw.source.identifier,
            description_html=job.get("description_html") or "",
            description_text=html_to_text(job.get("description_html") or ""),
            location=location,
            locations=locations,
            source_url=link,
            apply_url=canonical_url(link),  # applications start on the job page
            remote=RemoteStatus.REMOTE if mentions_remote(*locations) else None,
        )


def suspect_groups(items: list[dict]) -> list[list[dict]]:
    """Groups of items with the same title and place and text at least
    LOCALE_COPY_SIMILARITY alike: either one job's locale copies or twin openings."""
    by_key: dict[tuple[str, str], list[dict]] = {}
    for item in items:
        key = (item["title"].casefold(), item["location"].casefold())
        by_key.setdefault(key, []).append(item)
    found = []
    for group in by_key.values():
        if len(group) < 2:
            continue
        texts = {i["id"]: shingles(html_to_text(i["description_html"])) for i in group}
        alike = [
            i
            for i in group
            if any(
                similarity(texts[i["id"]], texts[j["id"]]) >= LOCALE_COPY_SIMILARITY
                for j in group
                if j is not i
            )
        ]
        # A job posted in several locales gets consecutive posting ids (one ID_STEP
        # apart); twin openings rarely do. Only items with such a neighbour are suspect.
        ids = {_numeric(i["id"]) for i in alike}
        alike = [
            i
            for i in alike
            if (n := _numeric(i["id"])) is not None and (n - ID_STEP in ids or n + ID_STEP in ids)
        ]
        if len(alike) > 1:
            found.append(alike)
    return found


async def _several_locales(items: list[dict], ctx: FetchContext) -> bool:
    """Whether the site offers more than one locale: its home page links to each
    (`?locale=en_US`). Unknown counts as several, so copies are still checked."""
    host = urlsplit(items[0]["link"]).netloc
    try:
        response = await ctx.get(f"https://{host}/")
    except FetchError:
        return True
    return len(set(_LOCALE_LINK.findall(response.text))) != 1


def _numeric(value: str) -> int | None:
    return int(value) if value.isdigit() else None


def collapse_locale_copies(items: list[dict], locales: dict[str, str]) -> list[dict]:
    """Within each suspect group, one item per job: items in *different* locales are
    copies of one job, items in the same locale are separate openings. Of each set of
    copies the lowest id is kept (stable between runs), the others listed as `copies`."""
    drop: set[str] = set()
    for group in suspect_groups(items):
        group = sorted(group, key=lambda i: (len(i["id"]), i["id"]))
        jobs: list[dict[str, dict]] = []  # each: locale -> item
        for item in group:
            locale = locales.get(item["id"], "")
            home = next((job for job in jobs if locale and locale not in job), None)
            if home is None:
                jobs.append({locale: item})
            else:
                home[locale] = item
        for job in jobs:
            keep, *others = sorted(job.values(), key=lambda i: (len(i["id"]), i["id"]))
            if others:
                keep["copies"] = [o["id"] for o in others]
                drop.update(o["id"] for o in others)
    return [i for i in items if i["id"] not in drop]


async def page_locales(items: list[dict], ctx: FetchContext) -> dict[str, str]:
    """The `lang` of each suspect item's job page ("en-US"). One request per item, and
    only for suspect groups; a failure fails the run rather than guess."""
    locales: dict[str, str] = {}
    groups = suspect_groups(items)
    if not groups or not await _several_locales(items, ctx):
        return locales  # a single-locale site has no copies
    for group in groups:
        for item in group:
            try:
                response = await ctx.get(item["link"])
            except FetchError as exc:
                raise IncompleteRun(f"locale check for job {item['id']} failed: {exc}") from exc
            lang = Selector(text=response.text).xpath("/html/@lang").get() or ""
            locales[item["id"]] = lang.strip().lower()
    return locales


def _strip_place(title: str, location: str) -> str:
    """Titles end with the place in brackets: "Assistant Manager (Gagret, Himachal Pradesh, IN)"."""
    title = " ".join(title.split())
    place = " ".join(location.split())
    if place and title.endswith(f"({place})"):
        title = title[: -len(place) - 2].strip()
    return title
