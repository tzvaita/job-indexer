"""Jobiqo job boards (sitemap + JSON-LD). See docs/connectors/jobiqo.md."""

from __future__ import annotations

import re
from typing import ClassVar

from indexer.connectors.families.jsonld import JsonLdBoardConnector


class JobiqoConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "jobiqo"
    name: ClassVar[str] = "Jobiqo"
    # e.g. jobs.nytimes.com/job/database-administrator-509944372
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/job/[^/]*-(?P<id>\d+)/?$")
    # The paged main sitemap (sitemap.xml?page=N) holds the jobs; /search/sitemap.xml
    # holds search-result pages, and some of its children are gone (NYT: 404).
    skip_sitemap: ClassVar[re.Pattern[str] | None] = re.compile(r"/search/|seo_search")
