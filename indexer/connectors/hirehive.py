"""HireHive career pages ({company}.hirehive.com). See docs/connectors/hirehive.md."""

from __future__ import annotations

import re
from typing import ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, SourceRef
from indexer.connectors.families.jsonld import ListPageJsonLdConnector

_SUB = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class HireHiveConnector(ListPageJsonLdConnector):
    platform: ClassVar[str] = "hirehive"
    name: ClassVar[str] = "HireHive"
    # hirehive.hirehive.com/speculative-application-cork-fVDsSf
    job_path: ClassVar[re.Pattern[str]] = re.compile(r"^/[a-z0-9-]+-(?P<id>[A-Za-z0-9]{6})/?$")

    def detect(self, url: str) -> SourceRef | None:
        host = urlsplit(url if "://" in url else f"https://{url}").netloc.lower()
        if not host.endswith(".hirehive.com") or host.count(".") != 2:
            return None
        sub = host.split(".")[0]
        if not _SUB.match(sub) or sub in ("www", "accounts", "dashboard", "cdn1", "storage"):
            return None
        return SourceRef(platform=self.platform, identifier=sub, url=f"https://{sub}.hirehive.com/")

    def list_url(self, source: SourceRef) -> str:
        if not _SUB.match(source.identifier):
            raise IncompleteRun(f"'{source.identifier}' is not a HireHive subdomain")
        return f"https://{source.identifier}.hirehive.com/"
