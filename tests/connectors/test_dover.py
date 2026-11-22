"""Dover connector against responses recorded live on 2026-11-22 (Accretio Africa:
17 jobs in its groups, one job's portal resource)."""

from __future__ import annotations

from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.dover import DoverConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS, RemoteStatus
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "dover"
dover = DoverConnector()


def ctx_for(*, unknown: bool = False) -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "careers-page-slug" in path:
            if unknown:
                return httpx.Response(404, json={"detail": "Not found."})
            return httpx.Response(200, text=(FIXTURES / "accretio_page.json").read_text())
        if path.endswith("/job-groups"):
            return httpx.Response(200, text=(FIXTURES / "accretio_groups.json").read_text())
        return httpx.Response(200, text=(FIXTURES / "accretio_job.json").read_text())

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_detect() -> None:
    ref = dover.detect("https://app.dover.com/jobs/accretioafrica/028dacdf-c07f-409b-93a7")
    assert ref is not None and ref.identifier == "accretioafrica"
    assert dover.detect("https://app.dover.com/") is None


async def test_accretio() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(dover, SourceRef("dover", "accretioafrica"), ctx)
    assert result.status == "ok" and result.listed == 17 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "028dacdf-c07f-409b-93a7-39776a4f222d")
    assert r.title == "Accountant"
    assert r.company == "Accretio Africa"
    assert r.location == "Lagos, Nigeria"
    assert r.remote == RemoteStatus.ONSITE
    assert r.employment_type is not None and r.employment_type.value == "full_time"
    assert r.posted_at is not None and r.posted_at.year == 2026


async def test_unknown_slug() -> None:
    async with ctx_for(unknown=True) as ctx:
        result = await dry_run(dover, SourceRef("dover", "nosuchco"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
