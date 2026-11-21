"""Workday connector against responses recorded live on 2026-11-21 (Temenos, 3M; the
facet layout of Accenture's 39,942-job site). Searches over the 2,000-result cap are
simulated, keeping Workday's real response shapes."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from indexer.connectors import workday as workday_module
from indexer.connectors.base import SourceRef
from indexer.connectors.workday import WorkdayConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "workday"
workday = WorkdayConnector()


def load(name: str):
    return json.loads((FIXTURES / name).read_text())


def temenos_ctx(*, fail_offset: int | None = None) -> FetchContext:
    pages = {0: load("temenos_page0.json"), 20: load("temenos_page20.json")}
    details = [load(f"temenos_detail_{i}.json") for i in range(3)]
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            offset = json.loads(request.content)["offset"]
            calls.append(f"search:{offset}")
            if offset == fail_offset:
                return httpx.Response(500)
            return httpx.Response(200, json=pages[offset])
        calls.append("detail")
        paths = [p["externalPath"] for p in pages[0]["jobPostings"][:3]]
        suffix = request.url.path.split("/temenoscareers", 1)[1]
        return httpx.Response(
            200, json=details[paths.index(suffix)] if suffix in paths else details[0]
        )

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.calls = calls  # type: ignore[attr-defined]
    return ctx


def site(identifier: str, company: str | None = None) -> SourceRef:
    return SourceRef(platform="workday", identifier=identifier, company_name=company)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [
        ("https://temenos.wd103.myworkdayjobs.com/temenoscareers", "temenos.wd103/temenoscareers"),
        ("https://3m.wd1.myworkdayjobs.com/en-US/Search/job/MX-Ensenada/x_R1", "3m.wd1/search"),
    ],
)
def test_detect(url: str, identifier: str) -> None:
    ref = workday.detect(url)
    assert ref is not None and ref.identifier == identifier


@pytest.mark.parametrize(
    "url", ["https://3m.wd1.myworkdayjobs.com/", "https://www.myworkday.com/3m/d/home.htmld"]
)
def test_detect_rejects(url: str) -> None:
    assert workday.detect(url) is None


async def test_temenos_pages_and_details() -> None:
    async with temenos_ctx() as ctx:
        result = await dry_run(workday, site("temenos.wd103/temenoscareers", "Temenos"), ctx)
    assert result.status == "ok" and len(result.records) == 28 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert ctx.calls[:2] == ["search:0", "search:20"]
    r = next(r for r in result.records if r.external_id.endswith("Sales-Account-Manager_JR2458"))
    assert r.title == "Sales Account Manager"
    assert r.company == "Temenos"
    assert r.location == "Johannesburg"
    assert r.employment_type == "full_time"
    assert r.requisition_id == "JR2458"
    assert r.posted_at is not None and r.posted_at.date().isoformat() == "2026-11-20"
    assert r.apply_url.endswith("/apply")
    # The daily-changing "Posted 3 Days Ago" is not part of the stored listing.
    assert all("postedOn" not in item.raw.data for item in result.items)


async def test_failed_page_fails_the_run() -> None:
    async with temenos_ctx(fail_offset=20) as ctx:
        result = await dry_run(workday, site("temenos.wd103/temenoscareers"), ctx)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


def test_3m_detail_remote_type() -> None:
    from indexer.connectors.base import RawJob

    detail = load("3m_detail.json")
    info = detail["jobPostingInfo"]
    raw = RawJob(
        source=site("3m.wd1/search", "3M"),
        external_id="/job/MX-Ensenada-Baja-Ca/Supervisor-de-Produccin--Ensenada_R01174152",
        data={"title": info["title"], "bulletFields": ["R01174152"]},
        detail={**info, "hiringOrganization": detail["hiringOrganization"]["name"]},
    )
    r = workday.normalise(raw)
    assert (r.remote, r.employment_type, r.company) == ("onsite", "full_time", "3M")
    assert r.source_url.startswith("https://3m.wd1.myworkdayjobs.com/Search/job/")


class CappedSite:
    """A site over the cap: the root search reports 2,000; facet values split it.

    Facet layout follows Accenture's real first page; counts are made small."""

    def __init__(self, *, true_total: int = 5, family_counts=(3, 2)):
        root = load("accenture_page0_facets.json")
        families = [f for f in root["facets"] if f["facetParameter"] == "jobFamilyGroup"][0]
        self.family_ids = [v["id"] for v in families["values"][: len(family_counts)]]
        for value, count in zip(families["values"], family_counts, strict=False):
            value["count"] = count
        families["values"] = families["values"][: len(family_counts)]
        time_type = [f for f in root["facets"] if f["facetParameter"] == "timeType"][0]
        time_type["values"] = [{**time_type["values"][0], "count": true_total}]
        self.root = root
        self.family_counts = dict(zip(self.family_ids, family_counts, strict=True))
        self.calls: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method != "POST":
            return httpx.Response(200, json=load("temenos_detail_0.json"))
        body = json.loads(request.content)
        self.calls.append(body["appliedFacets"])
        family = body["appliedFacets"].get("jobFamilyGroup")
        if not family:
            return httpx.Response(200, json={**self.root, "total": 2000})
        count = self.family_counts[family[0]]
        postings = [
            {"title": f"Job {family[0][:4]}-{i}", "externalPath": f"/job/X/{family[0][:6]}_{i}",
             "locationsText": "Dublin", "bulletFields": [f"R{i}"]}
            for i in range(count)
        ]  # fmt: skip
        return httpx.Response(200, json={"total": count, "jobPostings": postings, "facets": []})

    def ctx(self) -> FetchContext:
        return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                            transport=httpx.MockTransport(self.handler))  # fmt: skip


async def test_capped_search_is_split_by_facet() -> None:
    capped = CappedSite()
    async with capped.ctx() as ctx:
        result = await dry_run(
            workday, site("accenture.wd103/accenturecareers"), ctx, details=False
        )
    assert result.status == "ok" and result.listed == 5
    assert capped.calls[1:] == [{"jobFamilyGroup": [i]} for i in capped.family_ids]


async def test_split_that_misses_jobs_fails_the_run() -> None:
    # The time-type facet counts 6 jobs; the families only cover 5.
    capped = CappedSite(true_total=6)
    async with capped.ctx() as ctx:
        result = await dry_run(
            workday, site("accenture.wd103/accenturecareers"), ctx, details=False
        )
    assert result.status == "failed" and "facets count 6" in result.error


async def test_cap_without_facets_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"total": 2000, "jobPostings": [], "facets": []})

    async with FetchContext(user_agent="t", rate_per_host=0, max_attempts=1,
                            transport=httpx.MockTransport(handler)) as ctx:  # fmt: skip
        result = await dry_run(workday, site("big.wd1/careers"), ctx)
    assert result.status == "failed" and "can't be split" in result.error
    assert workday_module.CAP == 2000
