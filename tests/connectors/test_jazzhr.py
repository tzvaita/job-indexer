"""JazzHR connector against pages recorded live on 2026-11-21 (City of Leadville)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.jazzhr import JazzHRConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "jazzhr"
jazz = JazzHRConnector()


def ctx_for(*, unknown: bool = False, list_page: str = "cityofleadville_list.html") -> FetchContext:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if unknown:
            if request.url.host == "www.jazzhr.com":
                return httpx.Response(200, text="<html>JazzHR</html>")
            return httpx.Response(302, headers={"location": "https://www.jazzhr.com/"})
        if request.url.path == "/apply/jobs/":
            body = list_page if list_page.startswith("<") else (FIXTURES / list_page).read_text()
            return httpx.Response(200, text=body)
        job_id = request.url.path.rsplit("/", 1)[1]
        return httpx.Response(200, text=(FIXTURES / f"cityofleadville_{job_id}.html").read_text())

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.paths = paths  # type: ignore[attr-defined]
    return ctx


def site(name: str = "cityofleadville") -> SourceRef:
    return SourceRef(platform="jazzhr", identifier=name)


@pytest.mark.parametrize(
    ("url", "identifier"),
    [("https://cityofleadville.applytojob.com/apply", "cityofleadville"),
     ("https://CityOfLeadville.applytojob.com/apply/jobs/details/Q3cSIR2TOC", "cityofleadville")],
)  # fmt: skip
def test_detect(url: str, identifier: str) -> None:
    ref = jazz.detect(url)
    assert ref is not None and ref.identifier == identifier


def test_detect_rejects() -> None:
    assert jazz.detect("https://www.applytojob.com/") is None
    assert jazz.detect("https://www.jazzhr.com/") is None


async def test_leadville_jobs() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(jazz, site(), ctx)
    assert result.status == "ok" and result.listed == 3 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert ctx.paths.count("/apply/jobs/") == 1 and len(ctx.paths) == 4  # list + 3 pages
    r = next(r for r in result.records if r.external_id == "Q3cSIR2TOC")
    assert r.title == "Animal Care Supervisor"
    assert r.company == "City of Leadville"  # JSON-LD hiringOrganization
    assert r.location == "Leadville, CO"
    assert r.employment_type == "full_time"
    assert r.posted_at is not None and r.posted_at.date().isoformat() == "2026-10-28"
    assert r.source_url.startswith("https://cityofleadville.applytojob.com/apply/Q3cSIR2TOC")
    assert len(r.description_text) > 500


async def test_unknown_company_and_foreign_page() -> None:
    async with ctx_for(unknown=True) as ctx:
        missing = await dry_run(jazz, site("no-such-company-xyz123"), ctx)
    assert missing.status == "failed" and missing.error_class == "SourceNotFound"

    async with ctx_for(list_page="<html><body>Down for maintenance</body></html>") as ctx:
        odd = await dry_run(jazz, site(), ctx)
    assert odd.status == "failed" and odd.error_class == "IncompleteRun"


async def test_page_without_job_posting_json_ld() -> None:
    # Mazer's pages carry only an Organization JSON-LD block.
    page = (FIXTURES / "mazer_z6Kv4WwIpQ.html").read_text()
    listing = (
        '<html><body><table><tr id="row_1"><td><a class="job_title_link"'
        ' href="/apply/jobs/details/z6Kv4WwIpQ?&">Role</a></td><td>Columbus, OH</td></tr>'
        "</table></body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=listing if request.url.path == "/apply/jobs/" else page)

    async with FetchContext(user_agent="t", rate_per_host=0, max_attempts=1,
                            transport=httpx.MockTransport(handler)) as ctx:  # fmt: skip
        result = await dry_run(jazz, SourceRef("jazzhr", "mazer", company_name="Mazer"), ctx)
    [r] = result.records
    assert len(r.description_text) > 300 and r.company == "Mazer"


async def test_inactive_career_page() -> None:
    async with ctx_for(list_page="inactive_list.html") as ctx:
        result = await dry_run(jazz, site("fyst"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
