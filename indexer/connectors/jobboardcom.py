"""JobBoard.com job boards (HotLizard, UK; sitemap + JSON-LD). See docs/connectors/jobboardcom.md.

Checked live on 2026-11-28 (Supply Chain Online, Find My CV; both link jobboard.com and
carry HotLizard's markup): robots.txt names a sitemap index whose `/xml-sitemaps/N.xml`
files list job pages (`/jobs/{slug}/{id}-{n}/`), each with `JobPosting` JSON-LD (place,
salary, employment type, `validThrough`). The description in the JSON-LD is HTML escaped
a second time, which the family undoes. Boards are on their own domains: added by host.
"""

from __future__ import annotations

import re
from typing import ClassVar

from indexer.connectors.base import SourceRef
from indexer.connectors.families.jsonld import JsonLdBoardConnector


class JobBoardComConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "jobboardcom"
    name: ClassVar[str] = "JobBoard.com"
    # supplychainonline.co.uk/jobs/procurement-officer-london/38-1/
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/jobs/[^/]+/(?P<id>\d+-\d+)/?$")
    job_sitemap: ClassVar[re.Pattern[str]] = re.compile(r"/xml-sitemaps/")

    def detect(self, url: str) -> SourceRef | None:
        return None  # boards are on their own domains
