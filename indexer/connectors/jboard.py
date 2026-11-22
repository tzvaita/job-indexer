"""JBoard.io job boards (sitemap + JSON-LD). See docs/connectors/jboard.md."""

from __future__ import annotations

import re
from typing import ClassVar

from indexer.connectors.families.jsonld import JsonLdBoardConnector


class JBoardConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "jboard"
    name: ClassVar[str] = "JBoard.io"
    # couriergigs.com/jobs/581458174-delivery-driver-partner-dallas
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/jobs/(?P<id>\d+)-[^/]+/?$")
    # The index lists sitemap-jobs-1.xml, sitemap-jobs-2.xml, ... beside categories and tags.
    job_sitemap: ClassVar[re.Pattern[str]] = re.compile(r"sitemap-jobs", re.I)
    hosted_suffixes: ClassVar[tuple[str, ...]] = (".jboard.io",)
