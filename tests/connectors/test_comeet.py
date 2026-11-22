"""Comeet connector against TripleTen's careers page recorded live on 2026-11-22
(235 positions, gzipped)."""

from __future__ import annotations

import gzip
from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.comeet import ComeetConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS, RemoteStatus
from indexer.transport import FetchContext

PAGE = Path(__file__).parent.parent / "fixtures" / "comeet" / "tripleten.html.gz"
comeet = ComeetConnector()


def ctx_for(status: int = 200) -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        if status != 200:
            return httpx.Response(status)
        with gzip.open(PAGE, "rt") as fh:
            return httpx.Response(200, text=fh.read())

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_detect() -> None:
    ref = comeet.detect("https://www.comeet.com/jobs/tripleten/98.008/account-executive/AC.F50")
    assert ref is not None and ref.identifier == "tripleten/98.008"
    assert comeet.detect("https://www.comeet.com/jobs/") is None


async def test_tripleten() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(comeet, SourceRef("comeet", "tripleten/98.008"), ctx)
    assert result.status == "ok" and result.listed == 235 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "AC.F50")
    assert r.title == "Account Executive EU (B2B)"
    assert r.company == "TripleTen"
    assert r.location.startswith("Warszawa")
    assert r.remote == RemoteStatus.REMOTE
    assert "Requirements" in r.description_html


async def test_unknown_page() -> None:
    async with ctx_for(404) as ctx:
        result = await dry_run(comeet, SourceRef("comeet", "tripleten/98.008"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
