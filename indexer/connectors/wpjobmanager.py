"""WP Job Manager job boards (sitemap + JSON-LD). See docs/connectors/wpjobmanager.md."""

from __future__ import annotations

import re
from typing import ClassVar

from indexer.connectors.families.jsonld import JsonLdBoardConnector


class WpJobManagerConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "wpjobmanager"
    name: ClassVar[str] = "WP Job Manager"
    # e.g. jobs.blog/job/media-buyer-10/
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/job/[^/]+/?$")
    # Yoast names the plugin's sitemaps job_listing-sitemap.xml (and …-sitemap2.xml); the
    # résumé, company and candidate ones beside them are not jobs.
    job_sitemap: ClassVar[re.Pattern[str]] = re.compile(r"job_listing", re.I)
