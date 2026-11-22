"""The sitemap + JSON-LD board family (Group D), with JBoard and SmartJobBoard, against
pages recorded live on 2026-11-22: KC Gov Jobs (JBoard, 418 jobs in its sitemap) and the
Association for Psychological Science board (SmartJobBoard, 68 jobs)."""

from __future__ import annotations

import gzip
import re
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.families import jsonld as family
from indexer.connectors.jboard import JBoardConnector
from indexer.connectors.smartjobboard import SmartJobBoardConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures"
JB = FIXTURES / "jboard"
SJB = FIXTURES / "smartjobboard"
KC = SourceRef("jboard", "kcgovjobs.org", company_name="KC Gov Jobs")
APS = SourceRef("smartjobboard", "jobs.psychologicalscience.org")


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorded listings expire in December 2026; read them as of the recording day."""
    monkeypatch.setattr(family, "_now", lambda: datetime(2026, 11, 22, tzinfo=UTC))


def ctx_for(handler) -> FetchContext:
    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    return ctx


def kc_handler(job_page: httpx.Response | None = None, *, gzipped: bool = False):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        calls.append(path)
        if path == "/robots.txt":
            return httpx.Response(200, text=(JB / "kcgov_robots.txt").read_text())
        if path == "/sitemap.xml":
            return httpx.Response(200, text=(JB / "kcgov_sitemap.xml").read_text())
        if path.startswith("/sitemap-jobs"):
            body = (JB / "kcgov_sitemap-jobs-1.xml").read_bytes()
            return httpx.Response(200, content=gzip.compress(body) if gzipped else body)
        if path.startswith("/sitemap"):
            raise AssertionError(f"read a sitemap that isn't for jobs: {path}")
        return job_page or httpx.Response(200, text=(JB / "kcgov_job.html").read_text())

    handler.calls = calls  # type: ignore[attr-defined]
    return handler


def test_jboard_job_ids() -> None:
    jb = JBoardConnector()
    assert jb.job_id("https://kcgovjobs.org/jobs/148997000-on-call-direct-support") == "148997000"
    assert jb.job_id("https://kcgovjobs.org/jobs/categories") is None
    assert jb.job_id("https://kcgovjobs.org/blog/hello") is None


@pytest.mark.parametrize("gzipped", [False, True])
async def test_jboard_reads_only_the_job_sitemaps(gzipped: bool) -> None:
    handler = kc_handler(gzipped=gzipped)
    async with ctx_for(handler) as ctx:
        result = await dry_run(JBoardConnector(), KC, ctx, limit=1)
    assert result.status == "ok" and result.listed == 418
    assert [c for c in handler.calls if "sitemap" in c] == ["/sitemap.xml", "/sitemap-jobs-1.xml"]


async def test_jboard_listing_fields() -> None:
    async with ctx_for(kc_handler()) as ctx:
        result = await dry_run(JBoardConnector(), KC, ctx, limit=2)
    assert not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = result.records[0]
    assert r.title == "On-Call Direct Support Professional - Residential Division"
    assert r.company == "Johnson County, KS"  # the employer, not the board
    assert r.posted_at is not None and r.posted_at.year == 2025


@pytest.mark.parametrize(
    ("page", "why"),
    [
        (httpx.Response(404), "404"),
        (httpx.Response(410), "410"),
        (httpx.Response(200, text="<html><h1>This job has been filled</h1></html>"),
         "JobPosting markup removed"),
    ],
)  # fmt: skip
async def test_listed_but_gone(page: httpx.Response, why: str) -> None:
    async with ctx_for(kc_handler(page)) as ctx:
        result = await dry_run(JBoardConnector(), KC, ctx, limit=2)
    assert result.status == "ok", why  # nothing failed: the board said so itself
    assert result.gone == 2 and not result.records


async def test_listed_but_past_its_valid_through(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(family, "_now", lambda: datetime(2027, 1, 1, tzinfo=UTC))
    async with ctx_for(kc_handler()) as ctx:
        result = await dry_run(JBoardConnector(), KC, ctx, limit=1)
    assert result.gone == 1  # validThrough 2026-12-29


async def test_a_failed_sitemap_fails_the_run() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/sitemap-jobs"):
            return httpx.Response(500)
        return kc_handler()(request)

    async with ctx_for(handler) as ctx:
        result = await dry_run(JBoardConnector(), KC, ctx)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


def aps_handler(*, capped: bool = False):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/jobs/":
            if request.url.params.get("p"):
                if capped:  # the "load more" list stops short; pages are read instead
                    return httpx.Response(200, text=(SJB / "aps_jobs.html").read_text())
                return httpx.Response(200, text=(SJB / "aps_jobs_p4.html").read_text())
            if request.url.params.get("page"):
                text = (SJB / "aps_jobs_p4.html").read_text()  # stands in for each page
                return httpx.Response(200, text=text)
            return httpx.Response(200, text=(SJB / "aps_jobs.html").read_text())
        return httpx.Response(200, text=(SJB / "aps_job_14060.html").read_text())

    return handler


async def test_smartjobboard_whole_list_in_one_page() -> None:
    async with ctx_for(aps_handler()) as ctx:
        result = await dry_run(SmartJobBoardConnector(), APS, ctx, limit=1)
    assert result.status == "ok" and result.listed == 68
    r = result.records[0]
    assert r.company == "Carnegie Mellon University"
    assert r.employment_type is not None and r.employment_type.value == "full_time"
    assert re.search(r"/job/\d+/", r.source_url)


async def test_smartjobboard_capped_list_falls_back_to_pages() -> None:
    async with ctx_for(aps_handler(capped=True)) as ctx:
        result = await dry_run(SmartJobBoardConnector(), APS, ctx, limit=1)
    assert result.status == "ok" and result.listed == 68


async def test_sitemaps_are_chosen_by_path_not_host() -> None:
    """definitejobs.co.uk says "jobs" in its host; only job_listing sitemaps are read."""
    from indexer.connectors.wpjobmanager import WpJobManagerConnector

    index = (
        '<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<sitemap><loc>https://definitejobs.co.uk/resume-sitemap.xml</loc></sitemap>"
        "<sitemap><loc>https://definitejobs.co.uk/job_listing-sitemap1.xml</loc></sitemap>"
        "</sitemapindex>"
    )
    urls = (
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<url><loc>https://definitejobs.co.uk/job/welder/</loc></url></urlset>"
    )
    read: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        read.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="Sitemap: https://definitejobs.co.uk/sitemap_index.xml")
        if request.url.path == "/sitemap_index.xml":
            return httpx.Response(200, text=index)
        if request.url.path == "/job_listing-sitemap1.xml":
            return httpx.Response(200, text=urls)
        return httpx.Response(404)

    async with ctx_for(handler) as ctx:
        result = await dry_run(
            WpJobManagerConnector(), SourceRef("wpjobmanager", "definitejobs.co.uk"), ctx, limit=0
        )
    assert result.status == "ok" and result.listed == 1
    assert "/resume-sitemap.xml" not in read
