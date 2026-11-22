"""Manatal connector against Acxelsus' public jobs API recorded live on 2026-11-22 (6 jobs)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.manatal import ManatalConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

LIST = Path(__file__).parent.parent / "fixtures" / "manatal" / "acxelsus.json"
manatal = ManatalConnector()
SOURCE = SourceRef("manatal", "acxelsus", company_name="Acxelsus")


def ctx_for(*, paged: bool = False, unknown: bool = False) -> FetchContext:
    body = json.loads(LIST.read_text())

    def handler(request: httpx.Request) -> httpx.Response:
        if unknown:
            return httpx.Response(404)
        if not paged:
            return httpx.Response(200, json=body)
        page = int(request.url.params.get("page", 1))
        results = body["results"][(page - 1) * 4 : page * 4]
        nxt = f"https://www.careers-page.com/api/v1.0/c/acxelsus/jobs/?page={page + 1}"
        return httpx.Response(
            200, json={**body, "results": results, "next": nxt if page == 1 else None}
        )

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_detect() -> None:
    for url in ("https://acxelsus.careers-page.com/", "https://www.careers-page.com/acxelsus"):
        ref = manatal.detect(url)
        assert ref is not None and ref.identifier == "acxelsus"


async def test_acxelsus() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(manatal, SOURCE, ctx)
    assert result.status == "ok" and result.listed == 6 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "4526472")
    assert r.title == "Accounting & Operations Assistant"
    assert r.location == "Pasig, Metro Manila, Philippines"
    assert r.source_url == "https://www.careers-page.com/acxelsus/job/RYWV7956"


async def test_follows_next_links() -> None:
    async with ctx_for(paged=True) as ctx:
        result = await dry_run(manatal, SOURCE, ctx)
    assert result.status == "ok" and result.listed == 6


async def test_unknown() -> None:
    async with ctx_for(unknown=True) as ctx:
        result = await dry_run(manatal, SourceRef("manatal", "nosuch"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
