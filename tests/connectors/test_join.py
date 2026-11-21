"""JOIN.com connector against responses recorded live on 2026-11-21 (MOVESELL)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from indexer.connectors import join as join_module
from indexer.connectors.base import SourceRef
from indexer.connectors.join import JoinConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "join"
join = JoinConnector()
JOBS = json.loads((FIXTURES / "movesell_jobs.json").read_text())


class FakeJoin:
    def __init__(
        self, *, company_page: str = "movesell_company.html", row_count: int | None = None
    ):
        self.company_page = company_page
        self.row_count = row_count
        self.calls: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            body = json.loads(request.content)
            page = body["variables"]["input"]["paginationPage"]
            self.calls.append(f"graphql:{page['page']}")
            items = JOBS["data"]["publicJobs"]["items"]
            size = page["pageSize"]
            chunk = items[(page["page"] - 1) * size : page["page"] * size]
            rows = len(items) if self.row_count is None else self.row_count
            info = {"pageCount": -(-len(items) // size), "rowCount": rows}
            return httpx.Response(
                200, json={"data": {"publicJobs": {"items": chunk, "pageInfo": info}}}
            )
        self.calls.append(path)
        if path.count("/") == 2:  # /companies/{slug}: always MOVESELL's page
            if self.company_page == "404":
                return httpx.Response(404, text=(FIXTURES / "not_found.html").read_text())
            return httpx.Response(200, text=(FIXTURES / self.company_page).read_text())
        return httpx.Response(200, text=(FIXTURES / "movesell_job.html").read_text())

    def ctx(self) -> FetchContext:
        return FetchContext(
            user_agent="t",
            rate_per_host=0,
            backoff_base=0,
            max_attempts=1,
            transport=httpx.MockTransport(self.handler),
        )


def company(name: str = "movesell") -> SourceRef:
    return SourceRef(platform="join", identifier=name)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [
        ("https://join.com/companies/movesell", "movesell"),
        ("https://join.com/companies/MOVESELL/16930743-initiativbewerbung", "movesell"),
    ],
)
def test_detect(url: str, identifier: str) -> None:
    ref = join.detect(url)
    assert ref is not None and ref.identifier == identifier


@pytest.mark.parametrize(
    "url", ["https://join.com/", "https://join.com/jobs/x", "https://x.com/companies/a"]
)
def test_detect_rejects(url: str) -> None:
    assert join.detect(url) is None


async def test_movesell_jobs() -> None:
    fake = FakeJoin()
    async with fake.ctx() as ctx:
        result = await dry_run(join, company(), ctx)
    assert result.status == "ok" and len(result.records) == 3 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert fake.calls[:2] == ["/companies/movesell", "graphql:1"]
    by_id = {r.external_id: r for r in result.records}
    r = by_id["14292340"]
    assert r.title.startswith("Initiativbewerbung (m/w/d)")
    assert r.company == "MOVESELL GmbH"
    assert r.location == "Kiel, Germany"
    assert r.remote == "onsite"
    assert r.employment_type == "full_time"  # JSON-LD FULL_TIME
    assert r.posted_at is not None and r.posted_at.date().isoformat() == "2025-06-07"
    assert r.source_url == (
        "https://join.com/companies/movesell/16930743-initiativbewerbung-m-w-d-gestalte-mit-uns"
        "-die-zukunft-von-movesell"
    )
    assert "Das kannst Du erwarten" in r.description_text


async def test_paging_and_short_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(join_module, "PAGE_SIZE", 2)
    fake = FakeJoin()
    async with fake.ctx() as ctx:
        result = await dry_run(join, company(), ctx, details=False)
    assert result.listed == 3 and [c for c in fake.calls if c.startswith("graphql")] == [
        "graphql:1",
        "graphql:2",
    ]

    short = FakeJoin(row_count=5)
    async with short.ctx() as ctx:
        failed = await dry_run(join, company(), ctx, details=False)
    assert failed.status == "failed" and "reported 5" in failed.error


async def test_unknown_or_mismatched_company() -> None:
    async with FakeJoin(company_page="404").ctx() as ctx:
        missing = await dry_run(join, company(), ctx)
    assert missing.status == "failed" and missing.error_class == "SourceNotFound"

    # A page for another tenant (seen for new companies) must not be used.
    async with FakeJoin().ctx() as ctx:
        wrong = await dry_run(join, company("someoneelse"), ctx)
    assert wrong.status == "failed" and "belongs to 'movesell'" in wrong.error
