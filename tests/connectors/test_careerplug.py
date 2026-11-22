"""CareerPlug connector against pages recorded live on 2026-11-22 (Bear's Fitness: one
list page and a job)."""

from __future__ import annotations

from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.careerplug import CareerPlugConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "careerplug"
careerplug = CareerPlugConnector()
LIST = (FIXTURES / "bearsfit_jobs.html").read_text()
JOB = (FIXTURES / "bearsfit_1033389.html").read_text()


def ctx_for(handler) -> FetchContext:
    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_detect() -> None:
    ref = careerplug.detect("https://bearsfit.careerplug.com/jobs/1033389")
    assert ref is not None and ref.identifier == "bearsfit"


async def test_bears_fitness() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=LIST if request.url.path == "/jobs" else JOB)

    async with ctx_for(handler) as ctx:
        result = await dry_run(careerplug, SourceRef("careerplug", "bearsfit"), ctx, limit=1)
    assert result.status == "ok" and result.listed >= 1 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert result.records[0].title == "Membership Consultant"


async def test_pages_up_to_the_last_one_linked() -> None:
    """Page 1 links pages 2 and 3; page 2 comes back empty, so the run fails."""

    def page(n: int, jobs: list[int]) -> str:
        links = "".join(f'<a href="/jobs/{j}">job</a>' for j in jobs)
        return f'<html>{links}<a href="/jobs?page=2">2</a><a href="/jobs?page=3">3</a></html>'

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/jobs":
            return httpx.Response(200, text=JOB)
        n = int(request.url.params.get("page", 1))
        return httpx.Response(200, text=page(n, [] if n == 2 else [100 + n]))

    async with ctx_for(handler) as ctx:
        result = await dry_run(careerplug, SourceRef("careerplug", "acme"), ctx, limit=0)
    assert result.status == "failed" and result.error_class == "IncompleteRun"
