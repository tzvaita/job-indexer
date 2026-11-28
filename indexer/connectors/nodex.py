"""Nodex recruitment sites and job boards (UK; sitemap + JSON-LD). See docs/connectors/nodex.md.

Checked live on 2026-11-28 (Emotiv Tech; footer "Recruitment website by Nodex"):
`/sitemap.xml` lists every job page (`/job/{slug}/{id}`), each with `JobPosting` JSON-LD
(place, salary text, employment type, `validThrough`). Sites are on their own domains:
added by host.
"""

from __future__ import annotations

import re
from typing import ClassVar

from indexer.connectors.base import SourceRef
from indexer.connectors.families.jsonld import JsonLdBoardConnector


class NodexConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "nodex"
    name: ClassVar[str] = "Nodex"
    # emotivtech.co.uk/job/group-quality-manager-south-darenth-kent/846
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/job/[^/]+/(?P<id>\d+)/?$")

    def detect(self, url: str) -> SourceRef | None:
        return None  # sites are on their own domains
