"""JobBoard.io against AIA Oregon's board, recorded live on 2026-11-28 (at rung 2)."""

from __future__ import annotations

import gzip
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from indexer.connectors import get_connector
from indexer.connectors.base import SourceNotFound, SourceRef
from indexer.connectors.families import jsonld as family
from indexer.connectors.jobboardio import JobBoardIoConnector
from indexer.records import REQUIRED_FIELDS, EmploymentType
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "jobboardio"
HOST = "aiaoregon.jobboard.io"
board = JobBoardIoConnector()


def fixture(name: str) -> bytes:
    return gzip.decompress((FIXTURES / name).read_bytes())


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(family, "_now", lambda: datetime(2026, 11, 28, tzinfo=UTC))


def ctx_for(handler) -> FetchContext:
    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    files = {
        "/robots.txt": "robots.txt.gz",
        "/sitemap.xml": "sitemap.xml.gz",
        "/sitemaps/jobs/job_sitemap_details.xml": "job_sitemap.xml.gz",
        "/jobs/652272281-designer-3-portland-housing-at-mwa-architects": "job_652272281.html.gz",
    }
    if path in files:
        return httpx.Response(200, content=fixture(files[path]))
    if path.startswith("/sitemaps/"):
        raise AssertionError(f"read a sitemap without jobs: {path}")
    return httpx.Response(404)


def test_registered_detects_hosted_boards_and_uses_rung_2() -> None:
    assert isinstance(get_connector("jobboardio"), JobBoardIoConnector)
    ref = board.detect("https://aiaoregon.jobboard.io/jobs/1-x")
    assert ref is not None and ref.identifier == HOST
    assert board.detect("https://example.com/jobs/1-x") is None
    assert board.transport.client == "fingerprint"


async def test_lists_the_job_sitemap_only() -> None:
    async with ctx_for(handler) as ctx:
        jobs = [j async for j in board.list_jobs(SourceRef(board.platform, HOST), ctx)]
    assert len(jobs) == 12
    assert "652272281" in {j.external_id for j in jobs}


async def test_job_page_normalises() -> None:
    async with ctx_for(handler) as ctx:
        jobs = [j async for j in board.list_jobs(SourceRef(board.platform, HOST), ctx)]
        job = await board.fetch_detail(next(j for j in jobs if j.external_id == "652272281"), ctx)
    record = board.normalise(job)
    assert record.title == "Designer 3: Portland Housing"
    assert record.company == "MWA Architects"
    assert record.location == "Portland, Oregon, United States"
    assert record.employment_type == EmploymentType.FULL_TIME
    assert record.salary and record.salary.min == 68000 and record.salary.period == "year"
    assert not board.is_gone(job)  # valid through 2026-12-26
    for field in REQUIRED_FIELDS:
        assert getattr(record, field), field


async def test_an_unavailable_board_is_not_found() -> None:
    def closed(request: httpx.Request) -> httpx.Response:
        if request.url.host == "jobboard.io":
            return httpx.Response(200, text="<html><title>Currently Unavailable</title></html>")
        return httpx.Response(
            301, headers={"location": "https://jobboard.io/currently-unavailable/"}
        )

    async with ctx_for(closed) as ctx:
        with pytest.raises(SourceNotFound):
            async for _ in board.list_jobs(SourceRef(board.platform, "tccp.jobboard.io"), ctx):
                pass
