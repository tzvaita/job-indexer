"""UKG connector against responses recorded live on 2026-11-21: Southeast Restoration
(29 opportunities and one detail page) and INNOVIM (jobs in several places)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from indexer.connectors import ultipro as ukg_module
from indexer.connectors.base import SourceRef
from indexer.connectors.ultipro import UltiProConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "ultipro"
ukg = UltiProConnector()
SRG = "recruiting.ultipro.com/sou1053srgg/2aac115c-11d6-4f85-aad0-800f541fc4ff"
INNOVIM = "recruiting.ultipro.com/inn1001innv/0527fbb0-a492-46d7-8a6e-79430d1bc4e3"


def ctx_for(listing: str, *, short: bool = False) -> FetchContext:
    body = json.loads((FIXTURES / listing).read_text())
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/LoadSearchResults"):
            search = json.loads(request.content)["opportunitySearch"]
            calls.append(search["Skip"])
            page = body["opportunities"][search["Skip"] : search["Skip"] + search["Top"]]
            if short and search["Skip"]:
                page = page[:-1]
            return httpx.Response(200, json={**body, "opportunities": page})
        return httpx.Response(200, text=(FIXTURES / "srg_feb25c8e.html").read_text())

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.calls = calls  # type: ignore[attr-defined]
    return ctx


def test_detect() -> None:
    ref = ukg.detect(
        "https://recruiting.ultipro.com/SOU1053SRGG/JobBoard/2aac115c-11d6-4f85-aad0-800f541fc4ff/?q="
    )
    assert ref is not None and ref.identifier == SRG
    assert ukg.detect("https://recruiting.ultipro.com/SOU1053SRGG/") is None


async def test_southeast_restoration() -> None:
    async with ctx_for("srg_search.json") as ctx:
        result = await dry_run(
            ukg, SourceRef("ultipro", SRG, company_name="Southeast Restoration"), ctx
        )
    assert result.status == "ok" and result.listed == 29 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "feb25c8e-6253-4251-b0cf-40eeec874806")
    assert r.title == "Construction Project Manager - Restoration"
    assert r.location == "Canton, GA, US"
    assert r.requisition_id == "CONST001603"
    assert r.employment_type is not None and r.employment_type.value == "full_time"
    assert "Southeast Restoration" in r.description_text
    assert r.source_url.startswith("https://recruiting.ultipro.com/SOU1053SRGG/JobBoard/")


async def test_several_places() -> None:
    async with ctx_for("innovim_search.json") as ctx:
        result = await dry_run(
            ukg, SourceRef("ultipro", INNOVIM, company_name="INNOVIM"), ctx, limit=0
        )
    assert result.listed == 8


async def test_paging(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ukg_module, "PAGE_SIZE", 10)
    async with ctx_for("srg_search.json") as ctx:
        result = await dry_run(ukg, SourceRef("ultipro", SRG), ctx, limit=1)
    assert result.status == "ok" and result.listed == 29 and ctx.calls == [0, 10, 20]
    async with ctx_for("srg_search.json", short=True) as ctx:
        result = await dry_run(ukg, SourceRef("ultipro", SRG), ctx, limit=1)
    assert result.status == "failed" and result.error_class == "IncompleteRun"
