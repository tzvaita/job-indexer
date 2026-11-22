"""Zoho Recruit connector against Achieve Test Prep's careers page recorded live on
2026-11-22 (26 jobs embedded, gzipped)."""

from __future__ import annotations

import gzip
from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.zohorecruit import ZohoRecruitConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS, RemoteStatus
from indexer.transport import FetchContext

PAGE = Path(__file__).parent.parent / "fixtures" / "zohorecruit" / "achievetestprep.html.gz"
zoho = ZohoRecruitConnector()


def ctx_for() -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        with gzip.open(PAGE, "rt") as fh:
            return httpx.Response(200, text=fh.read())

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_detect() -> None:
    ref = zoho.detect("https://achievetestprep.zohorecruit.com/jobs/Careers")
    assert ref is not None and ref.identifier == "achievetestprep"
    ref = zoho.detect("https://acme.zohorecruit.eu/jobs/Careers")
    assert ref is not None and ref.identifier == "acme.zohorecruit.eu"


async def test_achieve_test_prep() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(zoho, SourceRef("zohorecruit", "achievetestprep"), ctx)
    assert result.status == "ok" and result.listed == 26
    assert all(result.coverage()[f] > 0.9 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "424687000044135455")
    assert r.title == "Appointment Setter - Remote"
    assert (
        r.location == "Remote" and r.remote == RemoteStatus.REMOTE
    )  # "Outside of United States" isn't a place
    assert r.employment_type is not None and r.employment_type.value == "full_time"
    assert r.posted_at is not None and r.posted_at.date().isoformat() == "2026-11-11"
    assert r.source_url.endswith("/jobs/Careers/424687000044135455/Appointment-Setter---Remote")


def test_job_page_javascript_string() -> None:
    """Job pages embed the job as `var jobs = JSON.parse('...')`, escaped JavaScript."""
    from indexer.connectors.zohorecruit import _embedded_jobs

    with gzip.open(PAGE.parent / "ventureglobal_job.html.gz", "rt") as fh:
        jobs = _embedded_jobs(fh.read())
    assert jobs is not None and len(jobs) == 1
    assert jobs[0]["id"] == "728438000003050001"
    assert "What You Can Expect" in jobs[0]["Job_Description"]


async def test_description_missing_from_the_list_comes_from_the_job_page() -> None:
    with gzip.open(PAGE.parent / "ventureglobal_job.html.gz", "rt") as fh:
        job_page = fh.read()
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/jobs/Careers":
            # The list with one job whose description is left out.
            entry = ('[{"id":"728438000003050001","Posting_Title":"Join Our Talent Community",'
                     '"City":"Barranquilla","Country":"Colombia","Publish":true}]')  # fmt: skip
            return httpx.Response(200, text=f"<input type='hidden' id='jobs' value='{entry}'>")
        return httpx.Response(200, text=job_page)

    async with FetchContext(user_agent="t", rate_per_host=0, max_attempts=1,
                            transport=httpx.MockTransport(handler)) as ctx:  # fmt: skip
        result = await dry_run(zoho, SourceRef("zohorecruit", "ventureglobalsolution"), ctx)
    [r] = result.records
    assert "What You Can Expect" in r.description_text
    assert any(c.startswith("/jobs/Careers/728438000003050001/") for c in calls)
