"""Avature connector against pages recorded live on 2026-11-22 (Consumer Direct Care
Network: 133 jobs over six list pages, gzipped, and one job page)."""

from __future__ import annotations

import gzip
from pathlib import Path

import httpx

from indexer.connectors.avature import AvatureConnector
from indexer.connectors.base import SourceRef
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS, RemoteStatus
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "avature"
avature = AvatureConnector()
SOURCE = SourceRef(
    "avature", "cdcn.avature.net/careers", company_name="Consumer Direct Care Network"
)


def ctx_for(*, skip_page: int | None = None, login: bool = False) -> FetchContext:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if login:
            return httpx.Response(200, text="<html>sign in</html>", request=request)
        if request.url.path.endswith("/SearchJobs"):
            offset = int(request.url.params.get("jobOffset", 0))
            calls.append(offset)
            if offset == skip_page:
                offset += 25  # a page served twice over: the legend won't line up
            with gzip.open(FIXTURES / f"cdcn_offset{offset}.html.gz", "rt") as fh:
                return httpx.Response(200, text=fh.read())
        return httpx.Response(200, text=(FIXTURES / "cdcn_9896.html").read_text())

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.calls = calls  # type: ignore[attr-defined]
    return ctx


def test_detect() -> None:
    ref = avature.detect("https://cdcn.avature.net/careers/SearchJobs?jobOffset=25")
    assert ref is not None and ref.identifier == "cdcn.avature.net/careers"
    ref = avature.detect("https://delta.avature.net/en_US/careers/JobDetail/Pilot/123")
    assert ref is not None and ref.identifier == "delta.avature.net/en_US/careers"
    assert avature.detect("https://koch.avature.net/") is None


async def test_every_page() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(avature, SOURCE, ctx, limit=1)
    assert result.status == "ok" and result.listed == 133
    assert ctx.calls == [0, 25, 50, 75, 100, 125]


async def test_job_page_fields() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(avature, SOURCE, ctx, limit=3)
    assert not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = result.records[0]  # every job page is the Accounting Supervisor's here
    assert r.location == "US - Remote" and r.remote == RemoteStatus.REMOTE
    assert r.employment_type is not None and r.employment_type.value == "full_time"
    assert r.salary is not None and (r.salary.min, r.salary.max) == (85000, 88000)
    assert r.posted_at is not None and r.posted_at.date().isoformat() == "2026-11-02"
    assert "JOB SUMMARY" in r.description_text


async def test_a_page_out_of_line_fails_the_run() -> None:
    async with ctx_for(skip_page=50) as ctx:
        result = await dry_run(avature, SOURCE, ctx, limit=1)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


async def one_job(identifier: str, fixture: str):
    listing = f'<html><a href="https://x.avature.net/careers/JobDetail/Job/{fixture.split("_")[1][:-5]}">Job</a></html>'

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/SearchJobs"):
            return httpx.Response(200, text=listing)
        return httpx.Response(200, text=(FIXTURES / fixture).read_text())

    async with FetchContext(user_agent="t", rate_per_host=0, max_attempts=1,
                            transport=httpx.MockTransport(handler)) as ctx:  # fmt: skip
        result = await dry_run(avature, SourceRef("avature", identifier, company_name="X"), ctx)
    return result


async def test_place_split_into_fields() -> None:
    result = await one_job("bmcrecruit.avature.net/careers", "bmc_47505.html")
    [r] = result.records
    assert r.location == "Houston, Texas, United States"
    assert r.posted_at is not None and r.posted_at.date().isoformat() == "2026-09-11"


async def test_older_layout_text() -> None:
    result = await one_job("lol.avature.net/careers", "landolakes_1941.html")
    # The advert's text is read; it names no place in a field, so it stays invalid.
    [invalid] = result.invalid
    assert all("description" not in e for e in invalid.errors)
