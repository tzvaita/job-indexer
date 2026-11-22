"""JobKit job boards (sitemap + JSON-LD). See docs/connectors/jobkit.md."""

from __future__ import annotations

import re
from typing import ClassVar

from indexer.connectors.families.jsonld import JsonLdBoardConnector


class JobKitConnector(JsonLdBoardConnector):
    platform: ClassVar[str] = "jobkit"
    name: ClassVar[str] = "JobKit"
    # jobs.rubyonrails.org/jobs/44738-senior-software-engineer-welcomehome-software
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/jobs/(?P<id>\d+)-[^/]+/?$")
