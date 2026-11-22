"""Niceboard job boards (sitemap + JSON-LD). See docs/connectors/niceboard.md."""

from __future__ import annotations

import re
from typing import ClassVar

from indexer.connectors.families.jsonld import JsonLdBoardConnector


class NiceboardConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "niceboard"
    name: ClassVar[str] = "Niceboard"
    # e.g. jobs.forcebrands.com/job/2586096-manager-commercial-finance
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/job/(?P<id>\d+)-[^/]+/?$")
