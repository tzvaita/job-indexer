"""WeRecruit career sites (careers.werecruit.io/fr/{company}). See docs/connectors/werecruit.md.

Checked live on 2026-11-28 (Armor Lux and others): each company's "Plan du site" page
(`/fr/{company}/site-map`) links every open offer (`/fr/{company}/offres/{slug}-{id}`),
and each offer page has `JobPosting` JSON-LD (place, employment type, posting date). An
unknown company or a removed offer answers 404. Every company and offer is also in
`careers.werecruit.io/sitemap.xml`, which is where the seed list came from.

The "candidature spontanée" (open application) link on every site isn't a job.
"""

from __future__ import annotations

import re
from typing import ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, SourceRef
from indexer.connectors.families.jsonld import ListPageJsonLdConnector

HOST = "careers.werecruit.io"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class WeRecruitConnector(ListPageJsonLdConnector):
    platform: ClassVar[str] = "werecruit"
    name: ClassVar[str] = "WeRecruit"
    # careers.werecruit.io/fr/armor-lux/offres/acheteur-2c0661
    job_path: ClassVar[re.Pattern[str]] = re.compile(
        r"^/(fr|en)(-[a-z]{2})?/[a-z0-9-]+/offres/(?P<slug>[^/]*-)?(?P<id>[0-9a-f]{6})/?$"
    )

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        segments = [s for s in parts.path.split("/") if s]
        host = parts.netloc.lower().removeprefix("www.")
        if host != HOST or len(segments) < 2 or not _SLUG.match(segments[1].lower()):
            return None
        company = segments[1].lower()
        if company in ("home", "formiframe", "redirecttopage"):
            return None
        return SourceRef(platform=self.platform, identifier=company, url=self._home(company))

    def job_id(self, url: str) -> str | None:
        found = self.job_path.search(urlsplit(url).path)
        if not found or (found.group("slug") or "").startswith("candidature-spontanee"):
            return None
        return found.group("id")

    def list_url(self, source: SourceRef) -> str:
        if not _SLUG.match(source.identifier):
            raise IncompleteRun(f"'{source.identifier}' is not a WeRecruit company slug")
        return f"{self._home(source.identifier)}/site-map"

    @staticmethod
    def _home(company: str) -> str:
        return f"https://{HOST}/fr/{company}"
