"""BambooHR connector against responses recorded live on 2026-11-21 (NetVendor: one
on-site, one remote and one hybrid job)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from indexer.connectors.bamboohr import BambooHRConnector
from indexer.connectors.base import SourceRef
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "bamboohr"
bamboo = BambooHRConnector()


def ctx_for(*, unknown: bool = False) -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        if unknown:
            if request.url.host == "www.bamboohr.com":
                return httpx.Response(200, text="<html>BambooHR</html>")
            return httpx.Response(302, headers={"location": "https://www.bamboohr.com/"})
        if request.url.path == "/careers/list":
            return httpx.Response(200, text=(FIXTURES / "netvendor_list.json").read_text())
        job_id = request.url.path.split("/")[2]
        return httpx.Response(200, text=(FIXTURES / f"netvendor_{job_id}.json").read_text())

    return FetchContext(
        user_agent="t",
        rate_per_host=0,
        backoff_base=0,
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    )


def site(name: str = "netvendor") -> SourceRef:
    return SourceRef(platform="bamboohr", identifier=name, company_name="NetVendor")


@pytest.mark.parametrize(
    ("url", "identifier"),
    [("https://netvendor.bamboohr.com/careers", "netvendor"),
     ("https://NetVendor.bamboohr.com/careers/93", "netvendor"),
     ("netvendor.bamboohr.com/jobs/embed2.php", "netvendor")],
)  # fmt: skip
def test_detect(url: str, identifier: str) -> None:
    ref = bamboo.detect(url)
    assert ref is not None and ref.identifier == identifier


@pytest.mark.parametrize("url", ["https://www.bamboohr.com/careers", "https://bamboohr.com/"])
def test_detect_rejects(url: str) -> None:
    assert bamboo.detect(url) is None


async def test_netvendor_jobs() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(bamboo, site(), ctx)
    assert result.status == "ok" and len(result.records) == 3 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    by_id = {r.external_id: r for r in result.records}
    onsite = by_id["81"]
    assert onsite.title == "Customer Service Representative"
    assert onsite.company == "NetVendor"
    assert onsite.location == "Tualatin, Oregon, United States"
    assert onsite.remote == "onsite"
    assert onsite.employment_type == "full_time"
    assert onsite.posted_at is not None and onsite.posted_at.date().isoformat() == "2026-05-05"
    assert (onsite.salary.min, onsite.salary.max, onsite.salary.currency, onsite.salary.period) == (
        Decimal("19"), Decimal("22"), "USD", "hour")  # fmt: skip
    assert onsite.source_url == "https://netvendor.bamboohr.com/careers/81"
    remote = by_id["93"]
    assert remote.remote == "remote"
    assert remote.location == "Remote (Portland, Oregon, United States)"
    assert by_id["100"].remote == "hybrid"
    assert by_id["100"].salary is None


async def test_unknown_company_redirects_home() -> None:
    async with ctx_for(unknown=True) as ctx:
        result = await dry_run(bamboo, site("no-such-company-xyz123"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"
