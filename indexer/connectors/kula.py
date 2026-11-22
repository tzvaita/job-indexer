"""Kula career pages (careers.kula.ai/{company}). See docs/connectors/kula.md."""

from __future__ import annotations

import re
from typing import ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, SourceRef
from indexer.connectors.families.jsonld import ListPageJsonLdConnector

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class KulaConnector(ListPageJsonLdConnector):
    platform: ClassVar[str] = "kula"
    name: ClassVar[str] = "Kula.ai"
    # careers.kula.ai/hire/19162-account-executive
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/[a-z0-9-]+/(?P<id>\d+)(-[^/]*)?/?$")

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        segments = [s for s in parts.path.split("/") if s]
        if (
            parts.netloc.lower() != "careers.kula.ai"
            or not segments
            or not _SLUG.match(segments[0])
        ):
            return None
        return SourceRef(
            platform=self.platform,
            identifier=segments[0],
            url=f"https://careers.kula.ai/{segments[0]}",
        )

    def list_url(self, source: SourceRef) -> str:
        if not _SLUG.match(source.identifier):
            raise IncompleteRun(f"'{source.identifier}' is not a Kula company slug")
        return f"https://careers.kula.ai/{source.identifier}"
