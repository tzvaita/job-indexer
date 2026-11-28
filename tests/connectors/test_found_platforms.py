"""Connectors built on 2026-11-28 for platforms that had no known live sources: Deel,
WeRecruit, HiringThing, Recooty, CareerSiteCloud, JobBoard.com, Nodex and TriNet Hire.
Each runs against pages recorded live that day (one source per platform), and checks the
listing, one normalised job and the platform's "not found" answer.
"""

from __future__ import annotations

import gzip
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from indexer.connectors import get_connector
from indexer.connectors.base import SourceNotFound, SourceRef
from indexer.connectors.families import jsonld as family
from indexer.records import REQUIRED_FIELDS, EmploymentType
from indexer.transport import FetchContext
from indexer.transport.blocks import RENDERED_HEADER

FIXTURES = Path(__file__).parent.parent / "fixtures"
DEEL_JOB = "/bytebridge/job-details/46a59760-3e63-469d-90a6-527bedf2cacb/overview"
RECOOTY_JOB = "/davis-cartage-company/hiring-local-class-a-driver-corunna-mi-da649"

# platform -> (source identifier, {path: fixture}, job id to check, expected fields)
CASES = {
    "deel": (
        "bytebridge",
        {
            "/bytebridge": "bytebridge.html.gz",
            DEEL_JOB: "job_46a59760.html.gz",
        },
        "46a59760-3e63-469d-90a6-527bedf2cacb",
        {
            "listed": 53,
            "company": "ByteBridge",
            "location": "Seoul, South Korea",
            "employment_type": EmploymentType.FULL_TIME,
        },
    ),
    "werecruit": (
        "armor-lux",
        {
            "/fr/armor-lux/site-map": "armor-lux_site-map.html.gz",
            "/fr/armor-lux/offres/acheteur-2c0661": "armor-lux_acheteur-2c0661.html.gz",
        },
        "2c0661",
        {
            "listed": 80,
            "title": "Acheteur F/H",
            "company": "ARMOR LUX",
            "location": "Quimper, Bretagne, FR",
            "employment_type": EmploymentType.FULL_TIME,
        },
    ),
    "hiringthing": (
        "demco.hiringthing.com",
        {
            "/api/rss.xml": "demco_rss.xml.gz",
            "/job/1076953/senior-designer": "demco_1076953.html.gz",
        },
        "1076953",
        {
            "listed": 14,
            "title": "Senior Designer",
            "company": "Demco, Inc.",
            "location": "Madison, WI, US",
        },
    ),
    "recooty": (
        "davis-cartage-company",
        {
            "/davis-cartage-company": "davis_p1.html.gz",
            RECOOTY_JOB: "davis_da649.html.gz",
        },
        "da649",
        {
            "listed": 23,
            "company": "Davis Cartage Company",
            "location": "Durand, Michigan, US",
            "employment_type": EmploymentType.FULL_TIME,
        },
    ),
    "careersitecloud": (
        "wpp.careersitecloud.com",
        {
            "/robots.txt": "wpp_robots.txt.gz",
            "/sitemap.xml": "wpp_sitemap.xml.gz",
            "/job-6b02d97f6f0c362170f68207-account-manager-toronto": "wpp_job.html.gz",
        },
        "6b02d97f6f0c362170f68207",
        {"listed": 2129, "title": "Account Manager", "company": "Tank", "location": "Toronto"},
    ),
    "jobboardcom": (
        "www.supplychainonline.co.uk",
        {
            "/robots.txt": "scol_robots.txt.gz",
            "/sitemap.xml": "scol_sitemap.xml.gz",
            "/xml-sitemaps/1.xml": "scol_sitemap_1.xml.gz",
            "/jobs/procurement-officer-london/38-1/": "scol_38-1.html.gz",
        },
        "38-1",
        {
            "listed": 8,
            "title": "Procurement Officer",
            "company": "Newlon Housing Trust",
            "location": "London, United Kingdom",
            "employment_type": EmploymentType.CONTRACT,
        },
    ),
    "nodex": (
        "www.emotivtech.co.uk",
        {
            "/robots.txt": "emotiv_robots.txt.gz",
            "/sitemap.xml": "emotiv_sitemap.xml.gz",
            "/job/group-quality-manager-south-darenth-kent/846": "emotiv_846.html.gz",
        },
        "846",
        {
            "listed": 35,
            "title": "Group Quality Manager",
            "company": "Emotiv Recruitment",
            "location": "South Darenth, Kent",
        },
    ),
    "trinet": (
        "6-ozeka-llc",
        {
            "/companies/6-ozeka-llc/jobs": "ozeka_jobs.html.gz",
            "/companies/6-ozeka-llc/jobs/8326-senior-manager-brand-marketing": "ozeka_8326.html.gz",
        },
        "8326",
        {
            "listed": 1,
            "title": "Senior Manager, Brand Marketing",
            "company": "Ozeka LLC",
            "location": "Manhattan Beach, CA",
            "employment_type": EmploymentType.FULL_TIME,
        },
    ),
}


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(family, "_now", lambda: datetime(2026, 11, 28, tzinfo=UTC))


def ctx_for(platform: str, routes: dict[str, str]) -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if platform == "recooty" and request.url.params.get("page"):
            name = f"davis_p{request.url.params['page']}.html.gz"
        elif path in routes:
            name = routes[path]
        else:
            return httpx.Response(404)
        # TriNet's pages were recorded through the browser, which marks them rendered.
        headers = {RENDERED_HEADER: "1"} if platform == "trinet" else {}
        body = gzip.decompress((FIXTURES / platform / name).read_bytes())
        return httpx.Response(200, content=body, headers=headers)

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


@pytest.mark.parametrize("platform", sorted(CASES))
async def test_lists_and_normalises(platform: str) -> None:
    identifier, routes, job_id, expected = CASES[platform]
    connector = get_connector(platform)
    async with ctx_for(platform, routes) as ctx:
        jobs = [j async for j in connector.list_jobs(SourceRef(platform, identifier), ctx)]
        job = await connector.fetch_detail(next(j for j in jobs if j.external_id == job_id), ctx)
    assert len({j.external_id for j in jobs}) == len(jobs) == expected["listed"]
    assert not connector.is_gone(job)
    record = connector.normalise(job)
    for field in REQUIRED_FIELDS:
        assert getattr(record, field), field
    for field, value in expected.items():
        if field != "listed":
            assert getattr(record, field) == value, field


def test_detect() -> None:
    cases = {
        "https://jobs.deel.com/LANDIGlobal/job-details/x": ("deel", "LANDIGlobal"),
        "https://careers.werecruit.io/fr/armor-lux/offres/a-2c0661": ("werecruit", "armor-lux"),
        "https://demco.hiringthing.com/job/1/x": ("hiringthing", "demco.hiringthing.com"),
        "https://jobs.recooty.com/davis-cartage-company": ("recooty", "davis-cartage-company"),
        "https://wpp.careersitecloud.com/search": ("careersitecloud", "wpp.careersitecloud.com"),
        "https://app.trinethire.com/companies/6-ozeka-llc/jobs/8326-x": ("trinet", "6-ozeka-llc"),
    }
    for url, (platform, identifier) in cases.items():
        ref = get_connector(platform).detect(url)
        assert ref is not None and ref.identifier == identifier, url
    assert get_connector("deel").detect("https://jobs.deel.com/job-boards") is None
    assert get_connector("werecruit").detect("https://careers.werecruit.io/fr/Home/Error") is None


def test_open_application_and_ids() -> None:
    werecruit, recooty = get_connector("werecruit"), get_connector("recooty")
    assert werecruit.job_id("/fr/armor-lux/offres/candidature-spontanee-364749") is None
    assert werecruit.job_id("/fr/armor-lux/offres/acheteur-2c0661") == "2c0661"
    assert recooty.job_id("/davis-cartage-company/local-class-a-driver-niles-mi-da648") == "da648"


async def test_recooty_reads_every_page() -> None:
    """Page 1 links pages 2 and 3; page 3 links no page 4."""
    _, routes, _, _ = CASES["recooty"]
    requested: list[str] = []
    async with ctx_for("recooty", routes) as ctx:
        original = ctx.get

        async def get(url, **kw):  # noqa: ANN001, ANN003, ANN202
            requested.append(url)
            return await original(url, **kw)

        ctx.get = get  # type: ignore[method-assign]
        jobs = [j async for j in get_connector("recooty").list_jobs(
            SourceRef("recooty", "davis-cartage-company"), ctx)]  # fmt: skip
    assert [u.rsplit("/", 1)[1] for u in requested] == [
        "davis-cartage-company",
        "davis-cartage-company?page=2",
        "davis-cartage-company?page=3",
    ]
    assert len(jobs) == 23


async def test_deel_unknown_company_is_not_found() -> None:
    page = gzip.decompress((FIXTURES / "deel" / "not_found.html.gz").read_bytes())

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=page)

    async with FetchContext(user_agent="t", rate_per_host=0, max_attempts=1,
                            transport=httpx.MockTransport(handler)) as ctx:  # fmt: skip
        with pytest.raises(SourceNotFound):
            async for _ in get_connector("deel").list_jobs(SourceRef("deel", "zz"), ctx):
                pass


def test_trinet_salary_is_usd() -> None:
    from indexer.connectors.base import RawJob
    from indexer.connectors.trinet import parse_job_page

    page = gzip.decompress((FIXTURES / "trinet" / "ozeka_8326.html.gz").read_bytes()).decode()
    detail = parse_job_page(page)
    assert detail["salary"].startswith("$100,000")
    raw = RawJob(
        source=SourceRef("trinet", "6-ozeka-llc"),
        external_id="8326",
        data={"url": "https://app.trinethire.com/x"},
        detail={"status": 200, **detail},
    )
    salary = get_connector("trinet").normalise(raw).salary
    assert salary and salary.currency == "USD" and salary.min == Decimal("100000")


def test_shared_jsonld_fixes() -> None:
    """Raw newlines inside JSON strings (Recooty), "-" placeholders (CareerSiteCloud),
    repeated region (Nodex), and descriptions escaped twice (JobBoard.com)."""
    from indexer.normalise import jsonld

    page = '<script type="application/ld+json">{"@type": "JobPosting", "title": "A\nB"}</script>'
    assert jsonld.job_postings(page)[0]["title"] == "A\nB"
    posting = {"jobLocation": {"address": {"addressLocality": "Dubai", "addressRegion": "-",
                                           "addressCountry": "United Arab Emirates"}}}  # fmt: skip
    assert jsonld.locations(posting) == ["Dubai, United Arab Emirates"]
    posting = {"jobLocation": {"address": {"addressLocality": "South Darenth, Kent",
                                           "addressRegion": "Kent"}}}  # fmt: skip
    assert jsonld.locations(posting) == ["South Darenth, Kent"]
    assert family._unescaped("&lt;p&gt;Hi&lt;/p&gt;") == "<p>Hi</p>"  # noqa: SLF001
    assert family._unescaped("<p>5 &lt; 6</p>") == "<p>5 &lt; 6</p>"  # noqa: SLF001
