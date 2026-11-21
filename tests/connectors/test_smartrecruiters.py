"""SmartRecruiters connector against responses recorded live on 2026-11-21 (Devoteam,
Equinox)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from indexer.connectors import smartrecruiters as sr_module
from indexer.connectors.base import SourceRef
from indexer.connectors.smartrecruiters import SmartRecruitersConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "smartrecruiters"
sr = SmartRecruitersConnector()


def load(name: str):
    return json.loads((FIXTURES / name).read_text())


class FakeSR:
    """Serves one company's list (paged by offset/limit) and its posting details."""

    def __init__(self, company: str, *, total: int | None = None):
        self.company = company
        self.jobs = load(f"{company}_list.json")["content"]
        self.total = total
        self.calls: list[str] = []
        self.fail_offsets: set[int] = set()
        self.fail_detail: set[str] = set()

    def handler(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.strip("/").split("/")  # v1 companies X postings [id]
        if len(parts) == 4:
            offset = int(request.url.params.get("offset", 0))
            limit = int(request.url.params.get("limit", 100))
            self.calls.append(f"list:{offset}")
            if offset in self.fail_offsets:
                return httpx.Response(503)
            total = len(self.jobs) if self.total is None else self.total
            page = self.jobs[offset : offset + limit]
            return httpx.Response(
                200, json={"offset": offset, "limit": limit, "totalFound": total, "content": page}
            )
        job_id = parts[4]
        self.calls.append(f"detail:{job_id}")
        if job_id in self.fail_detail:
            return httpx.Response(500)
        return httpx.Response(200, json=load(f"{self.company}_{job_id}.json"))

    def ctx(self) -> FetchContext:
        return FetchContext(
            user_agent="t",
            rate_per_host=0,
            backoff_base=0,
            max_attempts=1,
            transport=httpx.MockTransport(self.handler),
        )


def company(name: str) -> SourceRef:
    return SourceRef(platform="smartrecruiters", identifier=name)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [
        ("https://careers.smartrecruiters.com/Devoteam", "devoteam"),
        ("https://jobs.smartrecruiters.com/Equinox/744000162820505-pilates", "equinox"),
        ("https://api.smartrecruiters.com/v1/companies/RobertBosch/postings", "robertbosch"),
    ],
)
def test_detect(url: str, identifier: str) -> None:
    ref = sr.detect(url)
    assert ref is not None and ref.identifier == identifier


@pytest.mark.parametrize(
    "url",
    [
        "https://careers.smartrecruiters.com/",
        "https://jobs.smartrecruiters.com/external-referrals/company/Equinox/publication/x",
        "https://jobs.lever.co/devoteam",
    ],
)
def test_detect_rejects(url: str) -> None:
    assert sr.detect(url) is None


async def test_devoteam_postings_normalise() -> None:
    fake = FakeSR("devoteam")
    async with fake.ctx() as ctx:
        result = await dry_run(sr, company("devoteam"), ctx)
    assert result.status == "ok" and result.complete and not result.invalid
    assert len(result.records) == 3
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert fake.calls.count("list:0") == 1 and sum(c.startswith("detail") for c in fake.calls) == 3

    by_id = {r.external_id: r for r in result.records}
    hybrid = by_id["744000162776609"]
    assert hybrid.company == "Devoteam"
    assert hybrid.title.startswith("Devoteam Cyber Trust | Pentester")
    assert hybrid.location == "Lisboa, Lisboa, Portugal"
    assert hybrid.remote == "hybrid"
    assert hybrid.employment_type == "full_time"  # "permanent"
    assert hybrid.source_url.startswith("https://jobs.smartrecruiters.com/Devoteam/744000162776609")
    assert hybrid.posted_at is not None and hybrid.requisition_id
    assert "<h3>Job Description</h3>" in hybrid.description_html
    assert "Job Description" in hybrid.description_text

    assert by_id["744000161469530"].remote == "remote"
    intern = by_id["744000161741902"]
    assert (intern.employment_type, intern.remote) == ("internship", "onsite")


async def test_equinox_part_time_and_apply_url() -> None:
    fake = FakeSR("equinox")
    async with fake.ctx() as ctx:
        result = await dry_run(sr, company("equinox"), ctx)
    r = next(r for r in result.records if r.external_id == "744000162820505")
    assert r.employment_type == "part_time"
    assert r.requisition_id == "REF140E"
    assert r.apply_url.startswith("https://jobs.smartrecruiters.com/Equinox/744000162820505")
    assert r.salary is None


async def test_paging_by_offset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sr_module, "PAGE_SIZE", 2)
    fake = FakeSR("devoteam")
    async with fake.ctx() as ctx:
        result = await dry_run(sr, company("devoteam"), ctx, details=False)
    assert result.listed == 3
    assert [c for c in fake.calls if c.startswith("list")] == ["list:0", "list:2"]


async def test_short_count_or_failed_page_fails_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    short = FakeSR("devoteam", total=5)  # claims 5, serves 3
    async with short.ctx() as ctx:
        result = await dry_run(sr, company("devoteam"), ctx, details=False)
    assert result.status == "failed" and "reported 5" in result.error

    monkeypatch.setattr(sr_module, "PAGE_SIZE", 2)
    broken = FakeSR("devoteam")
    broken.fail_offsets = {2}
    async with broken.ctx() as ctx:
        result = await dry_run(sr, company("devoteam"), ctx, details=False)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


async def test_detail_failure_makes_the_run_partial() -> None:
    fake = FakeSR("equinox")
    fake.fail_detail = {"744000162820505"}
    async with fake.ctx() as ctx:
        result = await dry_run(sr, company("equinox"), ctx)
    # No stored detail to fall back on: that posting has no description and is invalid.
    assert result.status == "partial" and result.detail_failures == 1
    assert [i.external_id for i in result.invalid] == ["744000162820505"]


async def test_unknown_company_lists_nothing() -> None:
    fake = FakeSR("devoteam")
    fake.jobs = []
    async with fake.ctx() as ctx:
        result = await dry_run(sr, company("visa"), ctx)
    assert result.status == "ok" and result.listed == 0
