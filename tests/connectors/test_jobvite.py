"""Jobvite connector against pages recorded live on 2026-11-21 (Nutanix: five search
pages, 232 jobs; Natixis)."""

from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.jobvite import JobviteConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "jobvite"
jobvite = JobviteConnector()


def ctx_for(company: str, *, pages: dict[int, str] | None = None) -> FetchContext:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search"):
            p = int(request.url.params["p"])
            calls.append(f"p{p}")
            if pages is not None:
                return httpx.Response(200, text=pages[p])
            return httpx.Response(200, text=(FIXTURES / f"{company}_p{p}.html").read_text())
        calls.append("job")
        return httpx.Response(200, text=(FIXTURES / "natixis_job_oQXFAfwM.html").read_text())

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.calls = calls  # type: ignore[attr-defined]
    return ctx


def site(name: str) -> SourceRef:
    return SourceRef(platform="jobvite", identifier=name)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [("https://jobs.jobvite.com/nutanix", "nutanix"),
     ("https://jobs.jobvite.com/Natixis/job/oQXFAfwM", "natixis")],
)  # fmt: skip
def test_detect(url: str, identifier: str) -> None:
    ref = jobvite.detect(url)
    assert ref is not None and ref.identifier == identifier


def test_detect_rejects() -> None:
    assert jobvite.detect("https://jobs.jobvite.com/") is None
    assert jobvite.detect("https://www.jobvite.com/nutanix") is None


async def test_five_pages_with_ranges() -> None:
    async with ctx_for("nutanix") as ctx:
        result = await dry_run(jobvite, site("nutanix"), ctx, details=False)
    assert result.status == "ok" and result.listed == 232
    assert ctx.calls == ["p0", "p1", "p2", "p3", "p4"]


async def test_natixis_job() -> None:
    async with ctx_for("natixis") as ctx:
        result = await dry_run(jobvite, site("natixis"), ctx)
    assert result.listed == 9 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "oQXFAfwM")
    assert r.title == "Principal Data Scientist, AI & Automation"
    assert r.company == "Natixis Investment Managers"
    assert r.location.startswith("Boston")
    assert r.posted_at is not None and r.posted_at.date().isoformat() == "2026-08-17"
    assert r.salary is None  # baseSalary present but empty
    assert r.apply_url == "https://jobs.jobvite.com/natixis/job/oQXFAfwM/apply"


def _page(n: int, rows: list[str], start: int, end: int, total: int) -> str:
    body = "".join(
        f'<tr><td><a href="/x/job/{r}">Engineer</a></td><td>Oslo</td></tr>' for r in rows
    )
    return (f'<html><title>X Careers</title><table class="jv-job-list">{body}</table>'
            f'<div class="jv-pagination-text">{start}-{end} of {total}</div></html>')  # fmt: skip


async def test_job_on_both_sides_of_a_boundary_is_recovered_on_reread() -> None:
    # First read: "b" shows on both pages and "c" on neither (unstable sort).
    reads = {0: [["a", "b"], ["a", "b"]], 1: [["b", "d"], ["c", "d"]]}

    def handler(request: httpx.Request) -> httpx.Response:
        p = int(request.url.params["p"])
        rows = reads[p].pop(0) if len(reads[p]) > 1 else reads[p][0]
        return httpx.Response(200, text=_page(p, rows, 1 + 2 * p, 2 + 2 * p, 4))

    async with FetchContext(user_agent="t", rate_per_host=0, max_attempts=1,
                            transport=httpx.MockTransport(handler)) as ctx:  # fmt: skip
        result = await dry_run(jobvite, site("x"), ctx, details=False)
    assert result.status == "ok" and result.present_ids == {"a", "b", "c", "d"}


async def test_page_that_skips_rows_fails_and_unknown_company() -> None:
    pages = {0: _page(0, ["a", "b"], 1, 2, 6), 1: _page(1, ["e", "f"], 5, 6, 6)}
    async with ctx_for("x", pages=pages) as ctx:
        gap = await dry_run(jobvite, site("x"), ctx, details=False)
    assert gap.status == "failed" and "expected to start at 3" in gap.error

    unknown = (FIXTURES / "unknown_company.html").read_text()
    async with ctx_for("x", pages={0: unknown}) as ctx:
        missing = await dry_run(jobvite, site("ingrammicro"), ctx)
    assert missing.status == "failed" and missing.error_class == "SourceNotFound"
    assert re.search("Jobvite", unknown)


async def test_page_without_json_ld_uses_the_meta_line() -> None:
    page = (FIXTURES / "tylertech_job_oGuGAfwa.html").read_text()
    listing = _page(0, ["oGuGAfwa"], 1, 1, 1).replace("Oslo", "4 Locations")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=listing if request.url.path.endswith("/search") else page)

    async with FetchContext(user_agent="t", rate_per_host=0, max_attempts=1,
                            transport=httpx.MockTransport(handler)) as ctx:  # fmt: skip
        result = await dry_run(jobvite, site("tylertech"), ctx)
    [r] = result.records
    assert r.locations == [
        "Chicago, Illinois", "Troy, Michigan", "St. Louis, Missouri", "Kansas City, Missouri",
    ]  # fmt: skip
    assert (r.salary.min, r.salary.max, r.salary.currency, r.salary.period) == (
        70000, 90000, "USD", "year")  # fmt: skip
    assert "Account Executive is responsible" in r.description_text
