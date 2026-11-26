"""jobBoardHQ connector against pages recorded live on 2026-11-26.

Tokio Marine's board: the search page (20 rows), the postback to 100 rows (page 1), pages
2 to 4 by postback (384 jobs) and one job page. JB Andrews' board (afdwjobs): a search
page that shows "only the top 500 jobs". The recorded `__VIEWSTATE` values were replaced
with a placeholder to keep the fixtures small; the connector only echoes them back.
"""

from __future__ import annotations

import gzip
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.families import jsonld as family
from indexer.connectors.jobboardhq import JobBoardHqConnector, form_fields
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "jobboardhq"
TOKIO = FIXTURES / "tokiomarine"
HOST = "tokiomarinegroup.jobboardhq.com"
SOURCE = SourceRef("jobboardhq", HOST)
board = JobBoardHqConnector()


def page(name: str) -> str:
    return gzip.decompress((TOKIO / name).read_bytes()).decode()


SEARCH = page("search.html.gz")
ROWS = {n: page(f"rows100_p{n}.html.gz") for n in range(1, 5)}
JOB = page("job.html.gz")
CAPPED = gzip.decompress((FIXTURES / "afdwjobs_capped_search.html.gz").read_bytes()).decode()


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorded job is valid through 2026-12-07."""
    monkeypatch.setattr(family, "_now", lambda: datetime(2026, 11, 26, tzinfo=UTC))


def ctx_for(handler) -> FetchContext:
    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def tokio_handler(
    posts: list[dict[str, list[str]]], *, broken: dict[int, httpx.Response] | None = None
):
    """Serves the recording: GET /search, a postback to 100 rows, then `Page` postbacks."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/search":
            return httpx.Response(200, text=SEARCH)
        if request.method == "GET" and request.url.path.startswith("/job/"):
            return httpx.Response(200, text=JOB)
        if request.method == "POST" and request.url.path == "/search":
            form = parse_qs(request.content.decode(), keep_blank_values=True)
            posts.append(form)
            target = form["__EVENTTARGET"][0]
            if target == "ctl00$MainContent$ddlPageRows":
                assert form["ctl00$MainContent$ddlPageRows"] == ["100"]
                return httpx.Response(200, text=ROWS[1])
            if target == "Page":
                n = int(form["__EVENTARGUMENT"][0])
                if broken and n in broken:
                    return broken[n]
                return httpx.Response(200, text=ROWS[n])
        return httpx.Response(404)

    return handler


def test_detect() -> None:
    ref = board.detect("https://tokiomarinegroup.jobboardhq.com/job/vcqfmf/qa-automation-analyst")
    assert ref is not None and ref.identifier == HOST and ref.url == f"https://{HOST}/search"
    assert board.detect("https://admin.jobboardhq.com/") is None
    assert board.detect("https://www.jobboardhq.com/") is None
    assert board.detect("https://jobs.example.com/search") is None  # own domains: by host


def test_form_fields_send_empty_text_inputs_empty() -> None:
    """A text input without a value is sent empty (a browser's "on" default is for boxes
    only): sending "on" as the location makes the board answer "location invalid"."""
    from parsel import Selector

    fields = form_fields(Selector(text=SEARCH))
    assert fields["ctl00$MainContent$tbLocation"] == ""
    assert fields["ctl00$MainContent$ddlPageRows"] == "20"
    assert fields["__VIEWSTATE"] == "recorded-viewstate-removed"
    assert not any(name.endswith("btnSearch") for name in fields)


async def test_tokio_marine_every_page() -> None:
    posts: list[dict[str, list[str]]] = []
    async with ctx_for(tokio_handler(posts)) as ctx:
        result = await dry_run(board, SOURCE, ctx, limit=1)
    assert result.status == "ok" and not result.invalid
    assert result.listed == 384  # 100 + 100 + 100 + 84, as recorded
    # Page size first, then pages 2..4 in order, each carrying the page's view state.
    assert [p["__EVENTTARGET"][0] for p in posts] == ["ctl00$MainContent$ddlPageRows"] + [
        "Page"
    ] * 3
    assert [p["__EVENTARGUMENT"][0] for p in posts[1:]] == ["2", "3", "4"]
    assert all(p["__VIEWSTATE"] == ["recorded-viewstate-removed"] for p in posts)
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)


async def test_normalised_job() -> None:
    async with ctx_for(tokio_handler([])) as ctx:
        result = await dry_run(board, SOURCE, ctx, limit=1)
    job = result.records[0]
    assert job.title == "QA Automation Analyst"
    assert job.company == "Tokio Marine Canada"  # the employer, not the board
    assert job.location == "Toronto, ON, CA"
    assert job.salary is not None and (job.salary.min, job.salary.max) == (70000, 85000)
    assert job.posted_at == datetime(2026, 11, 26, 8, 26, tzinfo=UTC)
    assert job.requisition_id == "vcqfmf"
    assert job.source_url.startswith(f"https://{HOST}/job/vcqfmf/")
    # The Apply button's redirect, which forwards to the employer's own page.
    assert job.apply_url == f"https://{HOST}/applyredirect/vcqfmf"


async def test_listing_fields_change_the_listing() -> None:
    """Title and the company line are kept with the listing, so an edited job is re-read."""
    async with ctx_for(tokio_handler([])) as ctx:
        raws = [raw async for raw in board.list_jobs(SOURCE, ctx)]
    first = raws[0].data
    assert first["title"] and first["lastmod"] and first["url"].startswith(f"https://{HOST}/job/")


async def test_a_capped_board_fails_the_run() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text=CAPPED)

    async with ctx_for(handler) as ctx:
        result = await dry_run(
            board, SourceRef("jobboardhq", "afdwjobs.jobboardhq.com"), ctx, limit=0
        )
    assert result.status == "failed" and result.error_class == "IncompleteRun"
    assert "top 500" in (result.error or "")
    assert len(requests) == 1  # nothing read past the cap


@pytest.mark.parametrize(
    "answer, error",
    [
        (httpx.Response(200, text=ROWS[1]), "asked for page 3, got page 1"),
        (httpx.Response(500), "page 3 failed"),
        (httpx.Response(200, text=ROWS[3].replace("listRow", "gone")), "page 3 of 4 had no jobs"),
    ],
    ids=["same page again", "postback failed", "empty page"],
)
async def test_a_bad_page_fails_the_run(answer: httpx.Response, error: str) -> None:
    async with ctx_for(tokio_handler([], broken={3: answer})) as ctx:
        result = await dry_run(board, SOURCE, ctx, limit=0)
    assert result.status == "failed" and result.error_class == "IncompleteRun"
    assert error in (result.error or "")


async def test_no_board() -> None:
    async with ctx_for(lambda request: httpx.Response(404)) as ctx:
        result = await dry_run(board, SourceRef("jobboardhq", "nope.jobboardhq.com"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
