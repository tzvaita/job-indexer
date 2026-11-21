"""iCIMS connector against pages recorded live on 2026-11-21 (Apetito: three search
pages; Souto)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.icims import ICIMSConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "icims"
icims = ICIMSConnector()


def ctx_for(site: str, *, status: int = 200, empty_page: int | None = None) -> FetchContext:
    calls: list[str] = []
    jobs = sorted(FIXTURES.glob(f"{site}_job_*.html"))

    def handler(request: httpx.Request) -> httpx.Response:
        if status != 200:
            return httpx.Response(status, text="Not Found")
        if request.url.path == "/jobs/search":
            pr = int(request.url.params["pr"])
            calls.append(f"search:{pr}")
            if pr == empty_page:
                return httpx.Response(200, text="<html><body><ul></ul></body></html>")
            return httpx.Response(200, text=(FIXTURES / f"{site}_pr{pr}.html").read_text())
        calls.append("job")
        job_id = request.url.path.split("/")[2]
        match = [p for p in jobs if p.stem.endswith(job_id)]
        return httpx.Response(200, text=(match[0] if match else jobs[0]).read_text())

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.calls = calls  # type: ignore[attr-defined]
    return ctx


def site(name: str) -> SourceRef:
    return SourceRef(platform="icims", identifier=name)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [("https://careers-souto.icims.com/jobs/search?ss=1", "careers-souto"),
     ("https://nfpus-careers-aon.icims.com/jobs/1/x/job", "nfpus-careers-aon")],
)  # fmt: skip
def test_detect(url: str, identifier: str) -> None:
    ref = icims.detect(url)
    assert ref is not None and ref.identifier == identifier


def test_detect_rejects() -> None:
    assert icims.detect("https://www.icims.com/") is None
    assert icims.detect("https://careers.souto.com/") is None


async def test_three_pages_are_all_read() -> None:
    async with ctx_for("careers-apetito") as ctx:
        result = await dry_run(icims, site("careers-apetito"), ctx, details=False)
    assert result.listed == 43
    assert ctx.calls == ["search:0", "search:1", "search:2"]


async def test_souto_jobs() -> None:
    async with ctx_for("careers-souto") as ctx:
        result = await dry_run(icims, site("careers-souto"), ctx)
    assert result.status == "ok" and result.listed == 3 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "143302")
    assert r.title == "Bilingual Inventory Control"
    assert r.company == "SOUTO"
    assert r.employment_type == "full_time"
    assert r.posted_at is not None and r.posted_at.date().isoformat() == "2026-11-10"
    assert "Lawrenceville" in r.location
    assert (
        r.source_url
        == "https://careers-souto.icims.com/jobs/143302/bilingual-inventory-control/job"
    )


async def test_empty_middle_page_fails_and_unknown_site() -> None:
    async with ctx_for("careers-apetito", empty_page=1) as ctx:
        broken = await dry_run(icims, site("careers-apetito"), ctx, details=False)
    assert broken.status == "failed" and "had no jobs" in broken.error

    async with ctx_for("careers-apetito", status=404) as ctx:
        missing = await dry_run(icims, site("careers-nosuchcompanyxyz"), ctx)
    assert missing.status == "failed" and missing.error_class == "SourceNotFound"
