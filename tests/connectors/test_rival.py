"""Rival (SilkRoad) connector against pages recorded live on 2026-11-22 (Cameron
University: 41 jobs over two pages, gzipped, and one job)."""

from __future__ import annotations

import gzip
from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.rival import RivalConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "rival"
rival = RivalConnector()


def read(name: str) -> str:
    with gzip.open(FIXTURES / f"{name}.html.gz", "rt") as fh:
        return fh.read()


def ctx_for(*, drop_page: int | None = None) -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/Careers"):
            page = int(request.url.params.get("page", 1))
            if page == drop_page or page > 2:
                return httpx.Response(
                    200, text="<html><a href='/Cameron/Careers?page=2'>2</a></html>"
                )
            return httpx.Response(200, text=read(f"cameron_p{page}"))
        return httpx.Response(200, text=read("cameron_1657"))

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_detect() -> None:
    ref = rival.detect("https://jobs.silkroad.com/Cameron/Careers/jobs/1657")
    assert ref is not None and ref.identifier == "Cameron"


async def test_cameron() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(rival, SourceRef("rival", "Cameron"), ctx, limit=2)
    assert result.status == "ok" and result.listed == 41 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = result.records[0]
    assert r.title == "Groundskeeper, Grounds Services"
    assert r.employment_type is not None and r.employment_type.value == "full_time"


async def test_an_empty_page_before_the_last_fails() -> None:
    async with ctx_for(drop_page=1) as ctx:
        result = await dry_run(rival, SourceRef("rival", "Cameron"), ctx, limit=0)
    assert result.status == "failed" and result.error_class == "IncompleteRun"
