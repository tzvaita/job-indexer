"""GoHire career pages (jobs.gohire.io/{company}). See docs/connectors/gohire.md."""

from __future__ import annotations

import re
from typing import ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, SourceRef
from indexer.connectors.families.jsonld import ListPageJsonLdConnector

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class GoHireConnector(ListPageJsonLdConnector):
    platform: ClassVar[str] = "gohire"
    name: ClassVar[str] = "GoHire"
    # careers.gohire.io/ats-job-board-integrations-specialist-307892/ (where the company
    # page redirects to)
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/[a-z0-9-]+-(?P<id>\d{4,})/?$")

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        segments = [s for s in parts.path.split("/") if s]
        if parts.netloc.lower() != "jobs.gohire.io" or not segments or not _SLUG.match(segments[0]):
            return None
        return SourceRef(
            platform=self.platform,
            identifier=segments[0],
            url=f"https://jobs.gohire.io/{segments[0]}",
        )

    def list_url(self, source: SourceRef) -> str:
        if not _SLUG.match(source.identifier):
            raise IncompleteRun(f"'{source.identifier}' is not a GoHire company slug")
        return f"https://jobs.gohire.io/{source.identifier}"
