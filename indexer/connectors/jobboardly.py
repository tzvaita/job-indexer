"""Jobboardly job boards (sitemap + JSON-LD). See docs/connectors/jobboardly.md."""

from __future__ import annotations

import re
from typing import ClassVar

from indexer.connectors.families.jsonld import JsonLdBoardConnector


class JobboardlyConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "jobboardly"
    name: ClassVar[str] = "Jobboardly"
    # e.g. chirorecruit.com/jobs/chiropractor-7edf2ee8
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/jobs/[^/]*-(?P<id>[0-9a-f]{8})/?$")
