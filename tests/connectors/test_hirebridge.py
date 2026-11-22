"""HireBridge connector against pages recorded live on 2026-11-22 (Kiawah Island Club:
28 jobs, gzipped, and one job page)."""

from __future__ import annotations

import gzip
from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.hirebridge import HireBridgeConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "hirebridge"
hirebridge = HireBridgeConnector()


def read(name: str) -> str:
    with gzip.open(FIXTURES / f"{name}.html.gz", "rt") as fh:
        return fh.read()


def ctx_for() -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        name = "kiawah_list" if request.url.path.lower().endswith("list.aspx") else "kiawah_589781"
        return httpx.Response(200, text=read(name))

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_detect() -> None:
    ref = hirebridge.detect("https://recruit.hirebridge.com/v3/jobs/list.aspx?cid=6106")
    assert ref is not None and ref.identifier == "6106"


async def test_kiawah() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(
            hirebridge,
            SourceRef("hirebridge", "6106", company_name="Kiawah Island Club"),
            ctx,
            limit=2,
        )
    assert result.status == "ok" and result.listed == 28 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = result.records[0]
    assert r.title == "Bartender"
    assert r.location == "Kiawah Island Club"
    assert "Skills & Requirements" in r.description_html
