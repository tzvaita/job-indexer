"""SuccessFactors connector against feeds recorded live on 2026-11-21: Ferrari (32 items,
each job once per locale; its search page shows 16) and Luminous (28, no copies)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.successfactors import SuccessFactorsConnector, _strip_place
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "successfactors"
sf = SuccessFactorsConnector()
# The 16 ids Ferrari's own search page (en_US) listed on 2026-11-21.
FERRARI_SHOWN = {
    "1370262055", "1375429355", "1375434955", "1370505255", "1376014955", "1376780055",
    "1368678355", "1376861655", "1368963655", "1377230955", "1377288755", "1377391055",
    "1370255255", "1361462455", "1375750855", "1368285555",
}  # fmt: skip


def ctx_for(status: int = 200) -> FetchContext:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            calls.append("home")
            locales = ("en_US", "it_IT") if request.url.host == "jobs.ferrari.com" else ("en_IN",)
            links = "".join(f'<a href="/?locale={loc}">{loc}</a>' for loc in locales)
            return httpx.Response(200, text=f"<html>{links}</html>")
        if "/job/" in request.url.path:
            job_id = request.url.path.rstrip("/").split("/")[-1]
            calls.append(job_id)
            if request.url.host == "jobs.ferrari.com":
                lang = "en-US" if job_id in FERRARI_SHOWN else "it-IT"
            else:
                lang = "en-IN"
            return httpx.Response(200, text=f'<html lang="{lang}"><body>job</body></html>')
        name = FIXTURES / f"{request.url.host}.xml"
        if status != 200 or not name.exists():
            return httpx.Response(status if status != 200 else 404)
        return httpx.Response(200, text=name.read_text(), headers={"content-type": "text/xml"})

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.calls = calls  # type: ignore[attr-defined]
    return ctx


def test_detect() -> None:
    ref = sf.detect("https://ace1950.jobs2web.com/search/?q=")
    assert ref is not None and ref.identifier == "ace1950.jobs2web.com"
    ref = sf.detect("https://himalayawellness.jobs.hr.cloud.sap/")
    assert ref is not None and ref.identifier == "himalayawellness.jobs.hr.cloud.sap"
    assert sf.detect("https://jobs.ferrari.com/") is None  # custom domains are added by host


def test_strip_place() -> None:
    assert (
        _strip_place("Engineer (Gagret, Himachal Pradesh, IN)", "Gagret, Himachal Pradesh, IN")
        == "Engineer"
    )
    assert (
        _strip_place("Analyst (Onboarding) (Warszawa, PL)", "Warszawa, PL")
        == "Analyst (Onboarding)"
    )
    assert _strip_place("Analyst (Onboarding)", "Warszawa, PL") == "Analyst (Onboarding)"


async def test_ferrari_locale_copies_collapse() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(sf, SourceRef("successfactors", "jobs.ferrari.com"), ctx)
    assert result.status == "ok" and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    # 32 items, 16 jobs: every pair is one job in en-US and it-IT. Three pairs differ in
    # title or place ("(Soho, NY USA)" against "(USA)") and stay apart: 19 kept.
    assert result.listed == 19
    assert ctx.calls.count("home") == 1  # two locales offered, so the pairs are checked
    assert len(ctx.calls) == 27  # job pages read only for the 13 suspect pairs
    assert len({r.external_id for r in result.records} & FERRARI_SHOWN) >= 6
    r = next(r for r in result.records if r.title.startswith("Purchasing Legal Counsel"))
    assert r.title == "Purchasing Legal Counsel (Maranello)"
    assert r.company == "Ferrari S.p.A."
    assert r.location == "Maranello, IT"
    assert "<" not in r.description_text and len(r.description_text) > 1000


async def test_luminous_all_jobs() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(sf, SourceRef("successfactors", "careers.luminousindia.com"), ctx)
    # Luminous has a same-text pair 700 ids apart and none 100 apart, so no group is
    # suspect at all; the home page is read only when one is.
    # Two "Graduate Engineer Trainee" openings share text but not locale-copies: both
    # stay, as on the site's own search page (28).
    assert result.status == "ok" and result.listed == 28 and not result.invalid
    assert ctx.calls == []  # no suspect group, so neither the home page nor job pages


@pytest.mark.parametrize("status", [404, 410])
async def test_gone(status: int) -> None:
    async with ctx_for(status) as ctx:
        result = await dry_run(sf, SourceRef("successfactors", "jobs.example.com"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
