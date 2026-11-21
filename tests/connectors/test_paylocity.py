"""Paylocity connector against pages recorded live on 2026-11-21 (Infinity Sales Group)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.paylocity import PaylocityConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "paylocity"
paylocity = PaylocityConnector()
GUID = "84ddf5eb-7241-45ca-bc9e-b3d815b36b7b"


def ctx_for(*, unknown: bool = False) -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        if unknown:
            if request.url.path.endswith("JobNotFound"):
                return httpx.Response(200, text="<html>Not found</html>")
            return httpx.Response(302, headers={"location": "/Recruiting/Jobs/JobNotFound"})
        if "/All/" in request.url.path:
            return httpx.Response(200, text=(FIXTURES / "infinitysales_all.html").read_text())
        return httpx.Response(200, text=(FIXTURES / "job_3949882.html").read_text())

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


@pytest.mark.parametrize(
    "url",
    [f"https://recruiting.paylocity.com/Recruiting/Jobs/All/{GUID}",
     f"https://recruiting.paylocity.com/recruiting/jobs/All/{GUID.upper()}/Infinity-Sales"],
)  # fmt: skip
def test_detect(url: str) -> None:
    ref = paylocity.detect(url)
    assert ref is not None and ref.identifier == GUID


def test_detect_rejects() -> None:
    assert (
        paylocity.detect("https://recruiting.paylocity.com/Recruiting/Jobs/Details/3949882") is None
    )
    assert paylocity.detect("https://www.paylocity.com/") is None


async def test_infinity_sales_jobs() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(paylocity, SourceRef("paylocity", GUID), ctx)
    assert result.status == "ok" and result.listed == 2 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "3949882")
    assert r.title == "Inside Sales Specialist (Evening Hours)"
    assert r.company == "Infinity Sales Group LLC"  # ModuleTitle, not the JSON-LD's "ISG"
    assert r.location == "Boca Raton, FL, USA"
    assert r.posted_at is not None and r.posted_at.date().isoformat() == "2026-11-20"
    assert r.source_url.endswith("/Recruiting/Jobs/Details/3949882")
    assert r.apply_url.endswith("/Recruiting/Jobs/Apply/3949882")
    assert len(r.description_text) > 1000


async def test_unknown_company() -> None:
    async with ctx_for(unknown=True) as ctx:
        result = await dry_run(paylocity, SourceRef("paylocity", GUID), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"


async def test_page_without_jsonld_uses_its_sections() -> None:
    listing = (FIXTURES / "infinitysales_all.html").read_text()
    page = (FIXTURES / "job_4518690.html").read_text()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=listing if "/All/" in request.url.path else page)

    async with FetchContext(user_agent="t", rate_per_host=0, max_attempts=1,
                            transport=httpx.MockTransport(handler)) as ctx:  # fmt: skip
        result = await dry_run(paylocity, SourceRef("paylocity", GUID), ctx)
    r = result.records[0]
    assert "Be a Part of Something that Matters" in r.description_text
    assert r.employment_type is not None and r.employment_type.value == "full_time"
