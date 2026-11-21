"""Taleo Business Edition connector against pages recorded live on 2026-11-21
(AmeriHealth Caritas: two search pages, 17 jobs)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.taleo import TaleoConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "taleo"
taleo = TaleoConnector()
SOURCE = SourceRef("taleo", "phh02/amerinc/52", company_name="AmeriHealth Caritas")


def ctx_for(*, unknown: bool = False) -> FetchContext:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if unknown:
            if request.url.path.endswith("/searchResults"):
                return httpx.Response(302, headers={"location": "https://phh.tbe.taleo.net/error"})
            return httpx.Response(200, text="<html>error</html>")
        if request.url.path.endswith("/searchResults"):
            row = request.url.params.get("rowFrom", "0")
            calls.append(f"row{row}")
            return httpx.Response(200, text=(FIXTURES / f"amerinc_row{row}.html").read_text())
        rid = request.url.params["rid"]
        calls.append(f"job{rid}")
        name = (
            f"amerinc_{rid}.html"
            if (FIXTURES / f"amerinc_{rid}.html").exists()
            else "amerinc_45288.html"
        )
        return httpx.Response(200, text=(FIXTURES / name).read_text())

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.calls = calls  # type: ignore[attr-defined]
    return ctx


@pytest.mark.parametrize(
    ("url", "identifier"),
    [("https://phh.tbe.taleo.net/phh02/ats/careers/v2/searchResults?org=AMERINC&cws=52",
      "phh02/amerinc/52"),
     ("https://phe.tbe.taleo.net/phe01/ats/careers/v2/viewRequisition?org=ACDY28&cws=1&rid=9",
      "phe01/acdy28/1")],
)  # fmt: skip
def test_detect(url: str, identifier: str) -> None:
    ref = taleo.detect(url)
    assert ref is not None and ref.identifier == identifier


def test_detect_rejects() -> None:
    assert taleo.detect("https://phh.tbe.taleo.net/phh02/ats/careers/v2/searchResults") is None
    assert taleo.detect("https://example.taleo.net/careersection/2/jobsearch.ftl") is None


async def test_amerihealth_pages_and_jobs() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(taleo, SOURCE, ctx)
    assert result.status == "ok" and result.listed == 17 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert ctx.calls[:2] == ["row0", "row10"]
    r = next(r for r in result.records if r.external_id == "45336")
    assert r.title == "Account Executive"
    assert r.company == "AmeriHealth Caritas"
    assert r.location == "Newark, DE"
    assert r.requisition_id == "45336"
    assert "Role Overview" in r.description_text
    apply = httpx.URL(r.apply_url)
    assert apply.path.endswith("/applyRequisition")
    assert dict(apply.params) == {"org": "AMERINC", "cws": "52", "rid": "45336"}


async def test_unknown_org() -> None:
    async with ctx_for(unknown=True) as ctx:
        result = await dry_run(taleo, SourceRef("taleo", "phh02/nosuchorgxyz/1"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"


async def one_job(identifier: str, rid: str, fixture: str):
    page = (FIXTURES / fixture).read_text()
    listing = (
        f'<html><a class="viewJobLink" href="https://x.tbe.taleo.net/?rid={rid}">Job</a></html>'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        is_list = request.url.path.endswith("/searchResults")
        return httpx.Response(200, text=listing if is_list else page)

    async with FetchContext(user_agent="t", rate_per_host=0, max_attempts=1,
                            transport=httpx.MockTransport(handler)) as ctx:  # fmt: skip
        result = await dry_run(taleo, SourceRef("taleo", identifier, company_name="X"), ctx)
    [r] = result.records
    return r


async def test_location_field_with_another_label() -> None:
    r = await one_job("phe03/icann/1", "3438", "icann_3438.html")
    assert r.location == "Los Angeles"  # "Primary Location"


async def test_sidebar_type_and_employer_requisition() -> None:
    r = await one_job("phg02/iciservc/39", "5505", "iciservc_5505.html")
    assert r.location == "Washington, DC"
    assert r.employment_type is not None and r.employment_type.value == "full_time"
    assert r.requisition_id == "5165"  # "Req #", not the rid


async def test_sidebar_pay() -> None:
    r = await one_job("tre01/xnz8q7/1", "2377", "xnz8q7_2377.html")
    assert r.salary is not None and (r.salary.min, r.salary.max) == (77242, 92113)
    assert r.location == "City Hall"
