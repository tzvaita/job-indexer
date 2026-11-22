"""talentReef connector against responses recorded live on 2026-11-22 (AFD Group's IHOP
careers: the page's settings and the first 100 of 157 postings)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.talentreef import TalentReefConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS, SalaryPeriod
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "talentreef"
talentreef = TalentReefConnector()


def ctx_for(*, lose_second_page: bool = False) -> FetchContext:
    search = json.loads((FIXTURES / "afd_search_100.json").read_text())
    hits = search["hits"]["hits"]
    queries: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "careerPages/alias" in request.url.path:
            return httpx.Response(200, text=(FIXTURES / "afd_alias.json").read_text())
        body = json.loads(request.content)
        queries.append(body)
        page = hits[body["from"] : body["from"] + 40]  # serve 100 hits as 40 + 40 + 20
        if lose_second_page and body["from"] == 40:
            page = []
        out = {**search, "hits": {**search["hits"], "total": {"value": 100}, "hits": page}}
        return httpx.Response(200, json=out)

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.queries = queries  # type: ignore[attr-defined]
    return ctx


def test_detect() -> None:
    ref = talentreef.detect("https://apply.jobappnetwork.com/afd-group-ihop")
    assert ref is not None and ref.identifier == "afd-group-ihop"


async def test_afd_ihop() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(talentreef, SourceRef("talentreef", "afd-group-ihop"), ctx)
    assert result.status == "ok" and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    query = ctx.queries[0]["query"]["bool"]
    assert {"terms": {"clientId": ["10262"]}} in query["filter"]
    assert query["must_not"] == [{"term": {"internalOrExternal": "internalOnly"}}]
    r = next(r for r in result.records if r.title == "Assistant Manager")
    assert r.company == "IHOP"
    assert r.location == "Memphis, TN, US"
    assert r.salary is not None and r.salary.period == SalaryPeriod.YEAR
    assert r.source_url.endswith(".html")


async def test_a_lost_page_fails_the_run() -> None:
    async with ctx_for(lose_second_page=True) as ctx:
        result = await dry_run(talentreef, SourceRef("talentreef", "afd-group-ihop"), ctx)
    assert result.status == "failed" and result.error_class == "IncompleteRun"
