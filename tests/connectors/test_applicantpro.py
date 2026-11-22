"""ApplicantPro / iSolvedHire connector against pages recorded live on 2026-11-22
(Payroll & Benefit Solutions on isolvedhire.com: 8 jobs; a disabled ApplicantPro site)."""

from __future__ import annotations

from pathlib import Path

import httpx

from indexer.connectors.applicantpro import ApplicantProConnector, IsolvedHireConnector
from indexer.connectors.base import SourceRef
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS, RemoteStatus
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "applicantpro"


def ctx_for(*, disabled: bool = False) -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/jobs":
            name = "disabled.html" if disabled else "pbspay_jobs.html"
            return httpx.Response(200, text=(FIXTURES / name).read_text())
        if path.startswith("/core/jobs/"):
            assert path == "/core/jobs/3801"
            return httpx.Response(200, text=(FIXTURES / "pbspay_core_jobs.json").read_text())
        return httpx.Response(200, text=(FIXTURES / "pbspay_1861237.html").read_text())

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_detect_by_host() -> None:
    assert (
        IsolvedHireConnector().detect("https://pbspay.isolvedhire.com/jobs").identifier == "pbspay"
    )
    assert (
        ApplicantProConnector().detect("https://50floor.applicantpro.com/jobs").identifier
        == "50floor"
    )
    assert ApplicantProConnector().detect("https://pbspay.isolvedhire.com/jobs") is None


async def test_pbspay() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(IsolvedHireConnector(), SourceRef("isolvedhire", "pbspay"), ctx)
    assert result.status == "ok" and result.listed == 8 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "1861237")
    assert r.title == "Benefit Specialist"
    assert r.remote == RemoteStatus.ONSITE
    assert r.employment_type is not None and r.employment_type.value == "full_time"
    assert r.source_url == "https://pbspay.isolvedhire.com/jobs/1861237"


async def test_disabled_site() -> None:
    async with ctx_for(disabled=True) as ctx:
        result = await dry_run(ApplicantProConnector(), SourceRef("applicantpro", "acmeind"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
