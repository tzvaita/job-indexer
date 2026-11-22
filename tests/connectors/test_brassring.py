"""BrassRing connector against responses recorded live on 2026-11-22 (MSCCN: the search
page, with its token and session masked, and the first 50 of 1,848 jobs)."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.brassring import BrassRingConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "brassring"
brassring = BrassRingConnector()
SOURCE = SourceRef("brassring", "16030/6090", company_name="MSCCN")


def ctx_for(*, total: int = 50) -> FetchContext:
    with gzip.open(FIXTURES / "msccn_home.html.gz", "rt") as fh:
        home = fh.read()
    with gzip.open(FIXTURES / "msccn_page1.json.gz", "rt") as fh:
        page = json.load(fh)
    requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, text=home)
        if request.url.path.endswith("/JobDetails"):  # MSCCN's details add nothing new
            service = {"Jobdetails": {"JobDetailQuestions": []}, "partnername": "MSCCN"}
            return httpx.Response(200, json={"ServiceResponse": service})
        assert request.headers["rft"] == "TEST-TOKEN"
        body = json.loads(request.content)
        requests.append(body)
        jobs = page["Jobs"]["Job"] if body["PageNumber"] == 1 else []
        return httpx.Response(200, json={**page, "JobsCount": total, "Jobs": {"Job": jobs}})

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.requests_sent = requests  # type: ignore[attr-defined]
    return ctx


def test_detect() -> None:
    ref = brassring.detect(
        "https://sjobs.brassring.com/TGnewUI/Search/Home/Home?partnerid=16030&siteid=6090"
    )
    assert ref is not None and ref.identifier == "16030/6090"


async def test_msccn() -> None:
    async with ctx_for() as ctx:
        result = await dry_run(brassring, SOURCE, ctx)
    assert result.status == "ok" and result.listed == 50
    assert all(result.coverage()[f] > 0.8 for f in REQUIRED_FIELDS)
    body = ctx.requests_sent[0]
    assert body["EncryptedSessionValue"] == "TEST-SESSION" and body["PartnerId"] == "16030"
    r = next(r for r in result.records if r.external_id == "3400101")
    assert r.title == "Procurement Specialist - Cranberry, PA"
    assert r.location == "Cranberry, PA"  # from the title, the site has no place field
    assert r.requisition_id == "3400101"
    assert len(r.description_text) > 1000


async def test_short_of_the_count_fails() -> None:
    async with ctx_for(total=1848) as ctx:
        result = await dry_run(brassring, SOURCE, ctx)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


async def test_details_fill_text_place_pay_and_employer() -> None:
    """Westat's search carries no job text; its details do (with a place and a pay range)."""
    with gzip.open(FIXTURES / "msccn_home.html.gz", "rt") as fh:
        home = fh.read()
    job = {"Questions": [{"QuestionName": "reqid", "Value": "944821"},
                         {"QuestionName": "jobtitle", "Value": "Principal Research Associate"},
                         {"QuestionName": "siteid", "Value": "5197"}], "Link": ""}  # fmt: skip

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, text=home)
        if request.url.path.endswith("/JobDetails"):
            return httpx.Response(200, text=(FIXTURES / "westat_detail.json").read_text())
        return httpx.Response(200, json={"JobsCount": 1, "Jobs": {"Job": [job]}})

    async with FetchContext(user_agent="t", rate_per_host=0, max_attempts=1,
                            transport=httpx.MockTransport(handler)) as ctx:  # fmt: skip
        result = await dry_run(brassring, SourceRef("brassring", "82/5197"), ctx)
    [r] = result.records
    assert r.company == "Westat"
    assert len(r.description_text) > 1000
    assert r.location.startswith("NC - Durham")
