"""Trakstar connector against feeds recorded live on 2026-11-21 (Desert View Schools,
Qulinary). The "left Trakstar" page is synthetic: no such account was found to record."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from indexer.connectors import trakstar as trakstar_module
from indexer.connectors.base import SourceRef
from indexer.connectors.trakstar import TrakstarConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "trakstar"
trakstar = TrakstarConnector()
LEFT_PAGE = (
    "<html><body><h1>This employer is no longer using Trakstar Hire"
    " to collect applications.</h1></body></html>"
)


def ctx_for(account: str, *, page_status: int = 200, page: str = "<html>job</html>",
            total: int | None = None) -> FetchContext:  # fmt: skip
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "jsapi.recruiterbox.com":
            offset = int(request.url.params["offset"])
            limit = int(request.url.params["limit"])
            calls.append(f"list:{offset}")
            path = FIXTURES / f"{account}.json"
            if not path.exists():
                return httpx.Response(400, text=(FIXTURES / "invalid_client.json").read_text())
            body = json.loads(path.read_text())
            objects = body["objects"][offset : offset + limit]
            meta = {"offset": offset, "limit": limit, "total": total or body["meta"]["total"]}
            return httpx.Response(200, json={"meta": meta, "objects": objects})
        calls.append("page")
        return httpx.Response(page_status, text=page)

    ctx = FetchContext(
        user_agent="t",
        rate_per_host=0,
        backoff_base=0,
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    )
    ctx.calls = calls  # type: ignore[attr-defined]
    return ctx


def account(name: str, company: str | None = None) -> SourceRef:
    return SourceRef(platform="trakstar", identifier=name, company_name=company)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [
        ("https://qulinary.hire.trakstar.com/jobs/fk06es5/", "qulinary"),
        ("https://DigitalShift.hire.trakstar.com/", "digitalshift"),
        ("https://twonice.recruiterbox.com", "twonice"),
    ],
)
def test_detect(url: str, identifier: str) -> None:
    ref = trakstar.detect(url)
    assert ref is not None and ref.identifier == identifier


@pytest.mark.parametrize("url", ["https://hire.trakstar.com/", "https://jsapi.recruiterbox.com/v1"])
def test_detect_rejects(url: str) -> None:
    assert trakstar.detect(url) is None


async def test_openings_normalise() -> None:
    async with ctx_for("desertviewschools") as ctx:
        result = await dry_run(trakstar, account("desertviewschools", "Desert View Schools"), ctx)
    assert result.status == "ok" and len(result.records) == 4 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert ctx.calls == ["list:0", "page"]  # one page to confirm the account is open
    r = next(r for r in result.records if r.external_id == "fk0zfy6")
    assert r.title == "Special Education Teacher"
    assert r.company == "Desert View Schools"
    assert r.location == "Yuma, Arizona, United States"
    assert r.employment_type == "full_time"
    assert r.remote is None
    assert r.source_url == "https://desertviewschools.hire.trakstar.com/jobs/fk0zfy6/"


async def test_paging_and_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(trakstar_module, "PAGE_SIZE", 3)
    async with ctx_for("qulinary") as ctx:
        result = await dry_run(trakstar, account("qulinary"), ctx)
    assert result.listed == 4 and ctx.calls[:2] == ["list:0", "list:3"]

    async with ctx_for("qulinary", total=9) as ctx:
        short = await dry_run(trakstar, account("qulinary"), ctx)
    assert short.status == "failed" and "reported 9" in short.error


async def test_account_that_left_trakstar_is_gone() -> None:
    async with ctx_for("qulinary", page_status=404, page=LEFT_PAGE) as ctx:
        left = await dry_run(trakstar, account("qulinary"), ctx)
    assert left.status == "failed" and left.error_class == "SourceNotFound"

    # A 404 without the notice is one removed posting: the run goes on.
    async with ctx_for("qulinary", page_status=404, page="<html>Not found</html>") as ctx:
        one_gone = await dry_run(trakstar, account("qulinary"), ctx)
    assert one_gone.status == "ok" and one_gone.listed == 4


async def test_unknown_account() -> None:
    async with ctx_for("no-such-client-xyz") as ctx:
        result = await dry_run(trakstar, account("no-such-client-xyz"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
