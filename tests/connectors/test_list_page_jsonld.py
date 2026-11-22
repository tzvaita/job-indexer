"""Kula and FirstStage (careers page links + JSON-LD job pages), against pages recorded
live on 2026-11-22: Kula's own board (4 jobs) and FirstStage's own (1 job)."""

from __future__ import annotations

import gzip
from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.firststage import FirstStageConnector
from indexer.connectors.kula import KulaConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures"


def read(path: str) -> str:
    with gzip.open(FIXTURES / f"{path}.html.gz", "rt") as fh:
        return fh.read()


@pytest.mark.parametrize(
    ("connector", "source", "list_page", "job_page", "listed", "title"),
    [
        (KulaConnector(), SourceRef("kula", "hire", company_name="Kula"), "kula/hire_list",
         "kula/hire_19162", 4, "Account Executive"),
        (FirstStageConnector(), SourceRef("firststage", "firststage", company_name="First"),
         "firststage/first_list", "firststage/first_4gpRKqyttE", 1, "Founding Engineer"),
    ],
)  # fmt: skip
async def test_list_and_job_pages(connector, source, list_page, job_page, listed, title) -> None:
    list_html, job_html = read(list_page), read(job_page)

    def handler(request: httpx.Request) -> httpx.Response:
        is_list = request.url.path.rstrip("/") in ("/hire", "/jobs")
        return httpx.Response(200, text=list_html if is_list else job_html)

    async with FetchContext(user_agent="t", rate_per_host=0, max_attempts=1,
                            transport=httpx.MockTransport(handler)) as ctx:  # fmt: skip
        result = await dry_run(connector, source, ctx)
    assert result.status == "ok" and result.listed == listed and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert any(r.title == title for r in result.records)


def test_detect() -> None:
    assert (
        KulaConnector().detect("https://careers.kula.ai/hire/19162-account-executive").identifier
        == "hire"
    )
    assert FirstStageConnector().detect("https://acme.firststage.co/jobs").identifier == "acme"
