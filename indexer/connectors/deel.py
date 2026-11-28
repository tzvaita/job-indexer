"""Deel ATS career pages (jobs.deel.com/{company}). See docs/connectors/deel.md.

Checked live on 2026-11-28 (Klarna, ByteBridge and others found in the Common Crawl
index): the career page links every open job (`/{company}/job-details/{uuid}/overview`;
the page carries all of them at once, no paging), and each job page has `JobPosting`
JSON-LD with place, salary and employment type.

An unknown company answers HTTP 200 with the title "Job Board Not Found", and a removed
job "Job Not Found" without JSON-LD (which the family takes as closed).
"""

from __future__ import annotations

import re
from typing import ClassVar
from urllib.parse import urlsplit

from indexer.connectors.base import IncompleteRun, SourceNotFound, SourceRef
from indexer.connectors.families.jsonld import ListPageJsonLdConnector

HOST = "jobs.deel.com"
# Slugs are case-sensitive on Deel ("Range", "Cochrane"); identifiers keep their case.
_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_NOT_FOUND = re.compile(r"<title>\s*Job Board Not Found\s*</title>", re.I)
_NOT_COMPANIES = {"job-boards", "api", "_next", "static"}


class DeelConnector(ListPageJsonLdConnector):
    platform: ClassVar[str] = "deel"
    name: ClassVar[str] = "Deel"
    job_path: ClassVar[re.Pattern[str]] = re.compile(
        r"^/[^/]+/job-details/(?P<id>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
        r"(/overview)?/?$"
    )

    def detect(self, url: str) -> SourceRef | None:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        segments = [s for s in parts.path.split("/") if s]
        if parts.netloc.lower() != HOST or not segments:
            return None
        company = segments[0]
        if company.lower() in _NOT_COMPANIES or not _SLUG.match(company):
            return None
        return SourceRef(
            platform=self.platform, identifier=company, url=f"https://{HOST}/{company}"
        )

    def list_url(self, source: SourceRef) -> str:
        # The CLI and database lower-case identifiers; the source URL keeps the case.
        company = source.identifier
        if source.url and urlsplit(source.url).netloc.lower() == HOST:
            segments = [s for s in urlsplit(source.url).path.split("/") if s]
            if segments and segments[0].lower() == company.lower():
                company = segments[0]
        if not _SLUG.match(company):
            raise IncompleteRun(f"'{company}' is not a Deel company slug")
        return f"https://{HOST}/{company}"

    def check_list_page(self, source: SourceRef, html: str) -> None:
        if _NOT_FOUND.search(html):
            raise SourceNotFound(f"no Deel career page '{source.identifier}'")
