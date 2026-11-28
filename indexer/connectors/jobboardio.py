"""JobBoard.io job boards (sitemap + JSON-LD). See docs/connectors/jobboardio.md.

Checked live on 2026-11-28 (aiaoregon, nyccharterschools and others found in the Common
Crawl index): robots.txt names a sitemap index whose jobs sitemap lists every open job
(`/jobs/{id}-{slug}`), and each job page has full `JobPosting` JSON-LD (place, salary,
employment type, `validThrough`). Job pages answer plain clients with a Cloudflare
challenge but load at rung 2; robots.txt and the sitemaps load at rung 1.

A closed board redirects to `jobboard.io/currently-unavailable/`.
"""

from __future__ import annotations

import re
from typing import ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, SourceNotFound, Transport
from indexer.connectors.families.jsonld import _SITEMAP_LINE, GONE_STATUSES, JsonLdBoardConnector
from indexer.transport import FetchContext, FetchError


class JobBoardIoConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "jobboardio"
    name: ClassVar[str] = "JobBoard.io"
    # aiaoregon.jobboard.io/jobs/652272281-designer-3-portland-housing-at-mwa-architects
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/jobs/(?P<id>\d+)-[^/]+/?$")
    # The page, taxonomy and job sitemaps: only the job one lists jobs.
    job_sitemap: ClassVar[re.Pattern[str]] = re.compile(r"/sitemaps/jobs/")
    hosted_suffixes: ClassVar[tuple[str, ...]] = (".jobboard.io",)
    transport = Transport(client="fingerprint", rate_per_host=1.0)

    async def _roots(self, origin: str, ctx: FetchContext) -> list[str]:
        """As the family's, but a board that redirects to JobBoard.io's "currently
        unavailable" page is gone."""
        try:
            robots = await ctx.get(f"{origin}/robots.txt", allow=GONE_STATUSES)
        except FetchError as exc:
            raise IncompleteRun(f"robots.txt failed: {exc}") from exc
        final = urlsplit(str(robots.url))
        if final.netloc.endswith("jobboard.io") and final.path.startswith("/currently-unavailable"):
            raise SourceNotFound(f"{urlsplit(origin).netloc} is currently unavailable")
        named = _SITEMAP_LINE.findall(robots.text) if robots.status_code == 200 else []
        return named or [f"{origin}/sitemap.xml"]
