"""Wiley Madgex job boards (sitemap + JSON-LD). See docs/connectors/madgex.md."""

from __future__ import annotations

import re
from typing import ClassVar

from indexer.connectors.families.jsonld import JsonLdBoardConnector


class MadgexConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "madgex"
    name: ClassVar[str] = "Wiley Madgex"
    # jobs.sciencecareers.org/job/663512/postdoctoral-fellow/
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/job/(?P<id>\d+)/[^/]*/?$")
