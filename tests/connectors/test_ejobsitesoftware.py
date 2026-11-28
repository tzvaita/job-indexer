"""ejobsitesoftware.com boards against pages recorded live on 2026-11-28.

Eyetastic Jobs: the namespaced feed layout (`job:companyName`, `<link>`), 189 jobs, and a
search page showing 19 pages. ConnectAgri: the plain layout (`companyname`, `<links>`),
9 jobs on one page. Posters' contact emails in the feeds were replaced.
"""

from __future__ import annotations

import gzip
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from indexer.connectors import get_connector
from indexer.connectors.base import IncompleteRun, RawJob, SourceNotFound, SourceRef
from indexer.connectors.ejobsitesoftware import EjobsiteSoftwareConnector
from indexer.connectors.families import jsonld as family
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS, EmploymentType
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "ejobsitesoftware"
board = EjobsiteSoftwareConnector()


def fixture(name: str) -> bytes:
    return gzip.decompress((FIXTURES / name).read_bytes())


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(family, "_now", lambda: datetime(2026, 11, 28, tzinfo=UTC))


def ctx_for(handler) -> FetchContext:
    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def serve(prefix: str, *, feed: bytes | None = None, posts: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/rss/job.php":
            return httpx.Response(200, content=feed or fixture(f"{prefix}_feed.xml.gz"),
                                  headers={"content-type": "text/xml"})  # fmt: skip
        if path == "/job_search.php" and request.method == "POST":
            if posts is not None:
                posts.append(request.content.decode())
            return httpx.Response(200, content=fixture(f"{prefix}_search.html.gz"))
        if path == "/824/Optical-Manager-Arlington-VA.html":
            return httpx.Response(200, content=fixture("eyetastic_824.html.gz"))
        if path == "/118/Production-Chemist.html":
            return httpx.Response(200, content=fixture("connectagri_118.html.gz"))
        if path == "/1/Gone.html":
            return httpx.Response(302, headers={"location": "/error.php"})
        if path == "/error.php":
            return httpx.Response(200, text="<html><title>Board</title></html>")
        return httpx.Response(404)

    return handler


async def listed(host: str, prefix: str, **kw) -> list[RawJob]:
    async with ctx_for(serve(prefix, **kw)) as ctx:
        return [job async for job in board.list_jobs(SourceRef(board.platform, host), ctx)]


def test_registered_and_added_by_host() -> None:
    assert isinstance(get_connector("ejobsitesoftware"), EjobsiteSoftwareConnector)
    assert board.detect("https://www.eyetasticjobs.com/824/x.html") is None


async def test_namespaced_feed_lists_every_job_and_checks_the_pager() -> None:
    posts: list[str] = []
    jobs = await listed("www.eyetasticjobs.com", "eyetastic", posts=posts)
    assert len(jobs) == 189  # the search shows 19 pages of 10
    assert posts == ["action=search"]
    job = next(j for j in jobs if j.external_id == "824")
    assert job.data["url"] == "https://www.eyetasticjobs.com/824/Optical-Manager-Arlington-VA.html"
    assert job.data["companyname"] and job.data["description"]
    assert "contactemail" not in job.data  # the poster's address isn't kept


async def test_plain_feed_layout() -> None:
    jobs = await listed("www.connectagri.com", "connectagri")
    assert len(jobs) == 9
    job = next(j for j in jobs if j.external_id == "118")
    assert job.data["url"] == "https://www.connectagri.com/118/Production-Chemist.html"
    record = board.normalise(job)
    assert record.title == "Production Chemist"
    assert record.location and record.company


async def test_a_feed_shorter_than_the_search_fails_the_run() -> None:
    feed = fixture("eyetastic_feed.xml.gz")
    cut = feed[: feed.index(b"<item>", len(feed) // 2)] + b"</channel></rss>"
    with pytest.raises(IncompleteRun, match="19 pages"):
        await listed("www.eyetasticjobs.com", "eyetastic", feed=cut)


async def test_a_board_without_a_feed_is_not_found() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    async with ctx_for(handler) as ctx:
        with pytest.raises(SourceNotFound):
            async for _ in board.list_jobs(SourceRef(board.platform, "example.com"), ctx):
                pass


async def test_detail_adds_date_and_type_and_dry_run_is_valid() -> None:
    async with ctx_for(serve("eyetastic")) as ctx:
        source = SourceRef(board.platform, "www.eyetasticjobs.com")
        jobs = [j async for j in board.list_jobs(source, ctx)]
        job = await board.fetch_detail(next(j for j in jobs if j.external_id == "824"), ctx)
    assert not board.is_gone(job)
    record = board.normalise(job)
    assert record.posted_at is not None and record.posted_at.date().isoformat() == "2026-03-31"
    assert record.employment_type == EmploymentType.FULL_TIME
    assert record.source_url == record.apply_url == job.data["url"]
    assert "<p>" in record.description_html  # the feed's, not the page's twice-escaped one
    for field in REQUIRED_FIELDS:
        assert getattr(record, field), field


async def test_a_removed_job_redirects_to_the_error_page() -> None:
    raw = RawJob(source=SourceRef(board.platform, "www.eyetasticjobs.com"), external_id="1",
                 data={"url": "https://www.eyetasticjobs.com/1/Gone.html"})  # fmt: skip
    async with ctx_for(serve("eyetastic")) as ctx:
        raw = await board.fetch_detail(raw, ctx)
    assert board.is_gone(raw)


async def test_dry_run_on_the_recording() -> None:
    async with ctx_for(serve("connectagri")) as ctx:
        report = await dry_run(board, SourceRef(board.platform, "www.connectagri.com"), ctx,
                               details=False)  # fmt: skip
    assert report.status == "ok" and report.complete
    assert report.listed == 9 and not report.invalid
