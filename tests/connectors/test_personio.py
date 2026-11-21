"""Personio connector against responses recorded live on 2026-11-21: XML feeds from
AMSilk and Altendorf, and search.json + job pages from Elly & Stoffl (feed switched off)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.personio import PersonioConnector
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "personio"
personio = PersonioConnector()


class FakePersonio:
    def __init__(self, *, feed_off: set[str] = frozenset(), missing: bool = False):
        self.feed_off = feed_off
        self.missing = missing
        self.paths: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        company = request.url.host.split(".")[0]
        self.paths.append(f"{company}{request.url.path}")
        if self.missing:
            return httpx.Response(404, text="Page Not Found")
        if request.url.path == "/xml":
            if company in self.feed_off:
                return httpx.Response(404, text="Page Not Found")
            self.paths[-1] += f"?{request.url.query.decode()}" if request.url.query else ""
            lang = "_en" if request.url.params.get("language") == "en" else ""
            return httpx.Response(200, text=(FIXTURES / f"{company}{lang}.xml").read_text())
        prefix = "elly" if company.startswith("elly") else company
        if request.url.path == "/search.json":
            return httpx.Response(200, text=(FIXTURES / f"{prefix}_search.json").read_text())
        job_id = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, text=(FIXTURES / f"{prefix}_job_{job_id}.html").read_text())

    def ctx(self) -> FetchContext:
        return FetchContext(
            user_agent="t",
            rate_per_host=0,
            backoff_base=0,
            max_attempts=1,
            transport=httpx.MockTransport(self.handler),
        )


def site(name: str, company: str | None = None) -> SourceRef:
    return SourceRef(platform="personio", identifier=name, company_name=company)


@pytest.mark.parametrize(
    ("url", "identifier", "host"),
    [
        ("https://amsilk.jobs.personio.com", "amsilk", "amsilk.jobs.personio.com"),
        ("https://altendorf.jobs.personio.de/job/2867712?language=de", "altendorf",
         "altendorf.jobs.personio.de"),
    ],
)  # fmt: skip
def test_detect(url: str, identifier: str, host: str) -> None:
    ref = personio.detect(url)
    assert ref is not None and ref.identifier == identifier and ref.url == f"https://{host}"


@pytest.mark.parametrize(
    "url", ["https://jobs.personio.com/", "https://www.personio.com/", "https://amsilk.com/jobs"]
)
def test_detect_rejects(url: str) -> None:
    assert personio.detect(url) is None


async def test_xml_feed() -> None:
    fake = FakePersonio()
    async with fake.ctx() as ctx:
        result = await dry_run(personio, site("altendorf", "Altendorf"), ctx)
    assert result.status == "ok" and len(result.records) == 5 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert fake.paths == ["altendorf/xml"]  # one request, no job pages
    r = next(r for r in result.records if r.external_id == "2867712")
    assert r.title == "Ausbildung zum Industriekaufmann/-frau (m/w/d)"
    assert r.company == "Altendorf GmbH"  # subcompany
    assert r.location == "Minden"
    assert r.employment_type == "internship"  # "trainee"
    assert r.posted_at is not None and r.posted_at.isoformat() == "2026-10-29T13:26:00+00:00"
    assert r.source_url == "https://altendorf.jobs.personio.com/job/2867712"
    assert r.apply_url == r.source_url
    assert "<h3>" in r.description_html and len(r.description_text) > 200

    async with fake.ctx() as ctx:
        amsilk = await dry_run(personio, site("amsilk", "AMSilk"), ctx)
    # The intern position exists only in English: empty in the default (German) feed,
    # so the English feed is read once to fill it in.
    assert fake.paths[-2:] == ["amsilk/xml", "amsilk/xml?language=en"]
    assert not amsilk.invalid
    by_id = {r.external_id: r for r in amsilk.records}
    assert by_id["1585005"].title.startswith("Internship or Master")
    assert "<h3>" in by_id["1585005"].description_html
    assert by_id["435877"].description_html.startswith("<h3>Werde Teil von AMSilk")
    assert by_id["435877"].company == "AMSilk"  # no subcompany: the source's name
    assert by_id["435877"].employment_type == "full_time"  # permanent, full-time
    assert by_id["1585005"].employment_type == "internship"


async def test_feed_switched_off_falls_back_to_job_pages() -> None:
    fake = FakePersonio(feed_off={"ellyundstoffl-grandir"})
    async with fake.ctx() as ctx:
        result = await dry_run(personio, site("ellyundstoffl-grandir"), ctx)
    assert result.status == "ok" and len(result.records) == 2 and not result.invalid
    assert fake.paths == [
        "ellyundstoffl-grandir/xml",
        "ellyundstoffl-grandir/search.json",
        "ellyundstoffl-grandir/job/2052792",
        "ellyundstoffl-grandir/job/2052815",
    ]
    r = next(r for r in result.records if r.external_id == "2052792")
    assert r.title == "Early Childhood Educator (m/f/d)"
    assert r.company == "Elly & Stoffl GmbH"
    assert r.locations == ["München"]  # not repeated from the page's JSON-LD
    assert r.posted_at is not None and r.posted_at.date().isoformat() == "2025-08-01"
    assert r.employment_type == "full_time"  # JSON-LD lists FULL_TIME first
    assert "You have a degree" in r.description_text


async def test_position_in_no_feed_language_reads_the_job_page() -> None:
    fake = FakePersonio()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/xml":
            # Neither feed has the intern position's description.
            body = (FIXTURES / "amsilk.xml").read_text()
            return httpx.Response(200, text=body)
        fake.paths.append(request.url.path)
        return httpx.Response(200, text=(FIXTURES / "elly_job_2052792.html").read_text())

    async with FetchContext(
        user_agent="t", rate_per_host=0, max_attempts=1, transport=httpx.MockTransport(handler)
    ) as ctx:
        result = await dry_run(personio, site("amsilk", "AMSilk"), ctx)
    assert fake.paths == ["/job/1585005"]  # only the position left empty
    r = next(r for r in result.records if r.external_id == "1585005")
    assert "You have a degree" in r.description_text


async def test_job_page_without_json_ld() -> None:
    fake = FakePersonio(feed_off={"gfnw-connect"})
    async with fake.ctx() as ctx:
        result = await dry_run(personio, site("gfnw-connect", "Glasfaser NordWest"), ctx)
    assert result.status == "ok" and not result.invalid
    [r] = result.records
    assert r.title.startswith("Tiefbaumonteur")
    assert r.description_html.startswith("<h3>Wir suchen Dich!</h3>")
    assert "Sei Teil von etwas Großem" in r.description_text
    assert r.location == "Osnabrück"
    assert r.posted_at is None  # nothing on the page or in search.json says when


async def test_unknown_company() -> None:
    fake = FakePersonio(missing=True)
    async with fake.ctx() as ctx:
        result = await dry_run(personio, site("no-such-company-xyz"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"


async def test_broken_feed_fails_the_run() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>maintenance</html>")

    async with FetchContext(
        user_agent="t", rate_per_host=0, max_attempts=1, transport=httpx.MockTransport(handler)
    ) as ctx:
        result = await dry_run(personio, site("amsilk"), ctx)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


async def test_feed_positions_are_not_detailed_again_on_later_runs(db: str) -> None:
    from indexer.pipeline import run_source
    from tests.test_pipeline import add_source

    source_id = add_source("personio", "altendorf", company="Altendorf")
    fake = FakePersonio()
    async with fake.ctx() as ctx:
        first = await run_source(source_id, ctx)
    async with fake.ctx() as ctx:
        second = await run_source(source_id, ctx)
    assert (first.new, first.detail_requests) == (5, 5)  # calls, but no page requests
    assert (second.unchanged, second.detail_requests) == (5, 0)
    assert fake.paths == ["altendorf/xml", "altendorf/xml"]
