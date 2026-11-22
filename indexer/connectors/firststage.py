"""FirstStage career pages ({company}.firststage.co/jobs). See docs/connectors/firststage.md."""

from __future__ import annotations

import re
from typing import ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, SourceRef
from indexer.connectors.families.jsonld import ListPageJsonLdConnector

_SUB = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class FirstStageConnector(ListPageJsonLdConnector):
    platform: ClassVar[str] = "firststage"
    name: ClassVar[str] = "FirstStage"
    # firststage.firststage.co/jobs/4gpRKqyttE/view
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/jobs/(?P<id>[A-Za-z0-9]{6,})(/view)?/?$")

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(".firststage.co") or host.count(".") != 2:
            return None
        sub = host.split(".")[0]
        if not _SUB.match(sub) or sub in ("www", "go", "preview", "app"):
            return None
        return SourceRef(
            platform=self.platform, identifier=sub, url=f"https://{sub}.firststage.co/jobs"
        )

    def list_url(self, source: SourceRef) -> str:
        if not _SUB.match(source.identifier):
            raise IncompleteRun(f"'{source.identifier}' is not a FirstStage subdomain")
        return f"https://{source.identifier}.firststage.co/jobs"
