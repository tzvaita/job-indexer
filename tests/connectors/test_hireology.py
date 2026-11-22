"""Hireology connector against Flex HR's public careers API recorded live on 2026-11-22
(17 jobs)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from indexer.connectors import hireology as hireology_module
from indexer.connectors.base import SourceRef
from indexer.connectors.hireology import HireologyConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS, SalaryPeriod
from indexer.transport import FetchContext

LIST = Path(__file__).parent.parent / "fixtures" / "hireology" / "flexhr.json"
hireology = HireologyConnector()
SOURCE = SourceRef("hireology", "flexhr")


def ctx_for(*, short: bool = False) -> FetchContext:
    body = json.loads(LIST.read_text())

    def handler(request: httpx.Request) -> httpx.Response:
        page, size = int(request.url.params["page"]), int(request.url.params["page_size"])
        data = body["data"][(page - 1) * size : page * size]
        if short and page > 1:
            data = []
        return httpx.Response(200, json={**body, "data": data})

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_detect() -> None:
    for url in (
        "https://flexhr.hireology.careers/#Jobs",
        "https://careers.hireology.com/flexhr/2654215/description",
    ):
        ref = hireology.detect(url)
        assert ref is not None and ref.identifier == "flexhr"


async def test_flex_hr() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(hireology, SOURCE, ctx)
    assert result.status == "ok" and result.listed == 17 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "2654215")
    assert r.title == "MLS & Commercial Director"
    assert r.company == "Flex HR"
    assert r.location == "Memphis, TN"
    assert r.employment_type is not None and r.employment_type.value == "full_time"
    paid = [x for x in result.records if x.salary and x.salary.min == 140000]
    assert paid and paid[0].salary.period == SalaryPeriod.YEAR


async def test_paging_and_a_lost_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hireology_module, "PAGE_SIZE", 5)
    async with ctx_for() as ctx:
        result = await dry_run(hireology, SOURCE, ctx, limit=0)
    assert result.status == "ok" and result.listed == 17
    async with ctx_for(short=True) as ctx:
        result = await dry_run(hireology, SOURCE, ctx, limit=0)
    assert result.status == "failed" and result.error_class == "IncompleteRun"
