"""Search and API (build step 4). Done when: keyword, company and location search
returns correct paged results."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from indexer.closures import close_postings
from indexer.connectors.base import SourceRef
from indexer.db import session_scope
from indexer.jobs import sync_jobs
from indexer.models import Posting, Run
from indexer.normalise import company_key
from indexer.sources import upsert_source
from tests.test_closure_rules import jobs as fixture_jobs
from tests.test_dashboard import _posting
from tests.test_pipeline import FakeGreenhouse, add_source


def d(day: int) -> datetime:
    return datetime(2026, 11, day, 12, tzinfo=UTC)


# external id -> (source, posting fields)
POSTINGS = {
    "a1": ("acme", dict(title="Senior Backend Engineer", location="London", remote="hybrid",
                        posted_at=d(10))),
    "a2": ("acme", dict(title="Frontend Engineer", location="Berlin", posted_at=d(9))),
    "a3": ("acme", dict(title="Data Scientist", location="London", posted_at=d(8),
                        description_text="Python, statistics and some engineering.")),
    "a4": ("acme", dict(title="Backend Engineer", location="Remote - US", remote="remote",
                        posted_at=d(7), salary_min=Decimal(150000), salary_max=Decimal(190000),
                        salary_currency="USD", salary_period="year")),
    "a5": ("acme", dict(title="Backend Engineer, Payments", location="London", posted_at=d(12),
                        status="closed", closed_at=d(13))),
    "g1": ("globex", dict(title="Backend Engineers Lead", location="New York",
                          employment_type="full_time", posted_at=d(11))),
    "g2": ("globex", dict(title="Product Designer", location="London", posted_at=None)),
    "g3": ("globex", dict(title="Site Reliability Engineer", location="London, UK",
                          locations=["London, UK", "Dublin"], posted_at=d(5))),
}  # fmt: skip
OPEN = {k for k, (_, f) in POSTINGS.items() if f.get("status", "open") == "open"}


@pytest.fixture
def index(db: str) -> dict[str, int]:
    """Two employers on two platforms; returns external id -> job id."""
    with session_scope() as session:
        sources = {
            "acme": upsert_source(session, SourceRef("greenhouse", "acme"), company_name="Acme"),
            "globex": upsert_source(session, SourceRef("lever", "globex"), company_name="Globex"),
        }
        company = {"acme": "Acme, Inc.", "globex": "Globex"}
        rows = []
        for ext, (src, fields) in POSTINGS.items():
            p = _posting(sources[src], ext, company=company[src], **fields)
            if "description_text" in fields:
                p.description_html = f"<p>{fields['description_text']}</p>"
            session.add(p)
            rows.append(p)
        session.flush()
        sync_jobs(session, [p.id for p in rows])
        return dict(session.execute(select(Posting.external_id, Posting.job_id)).all())


def client() -> TestClient:
    from indexer.api.app import app

    return TestClient(app)


def ids(response) -> list[int]:
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["items"]]


def jobs_for(index: dict[str, int], *exts: str) -> set[int]:
    return {index[e] for e in exts}


def all_pages(c: TestClient, params: dict, limit: int) -> list[int]:
    seen: list[int] = []
    cursor = None
    for _ in range(50):
        page = c.get(
            "/v1/jobs", params={**params, "limit": limit, **({"cursor": cursor} if cursor else {})}
        )
        assert page.status_code == 200, page.text
        body = page.json()
        assert len(body["items"]) <= limit
        seen += [i["id"] for i in body["items"]]
        cursor = body["next_cursor"]
        if cursor is None:
            return seen
    raise AssertionError("paging did not end")


# --- the done-when checks ----------------------------------------------------------


def test_keyword_search_stems_and_ranks_titles_first(index: dict[str, int]) -> None:
    c = client()
    found = ids(c.get("/v1/jobs", params={"q": "backend engineer"}))
    # "Engineers" matches "engineer"; the closed Payments role is hidden.
    assert set(found) == jobs_for(index, "a1", "a4", "g1")

    found = ids(c.get("/v1/jobs", params={"q": "engineer"}))
    assert set(found) == jobs_for(index, "a1", "a2", "a3", "a4", "g1", "g3")
    assert found[-1] == index["a3"]  # only its description mentions engineering

    assert ids(c.get("/v1/jobs", params={"q": '"data scientist"'})) == [index["a3"]]
    assert ids(c.get("/v1/jobs", params={"q": "engineer -backend"})) != []
    assert index["a1"] not in ids(c.get("/v1/jobs", params={"q": "engineer -backend"}))
    assert ids(c.get("/v1/jobs", params={"q": "globex"})) == ids(
        c.get("/v1/jobs", params={"q": "globex", "limit": 100})
    )
    assert set(ids(c.get("/v1/jobs", params={"q": "globex"}))) == jobs_for(index, "g1", "g2", "g3")


def test_company_filter(index: dict[str, int]) -> None:
    c = client()
    acme = jobs_for(index, "a1", "a2", "a3", "a4")
    assert set(ids(c.get("/v1/jobs", params={"company": "acme"}))) == acme
    assert set(ids(c.get("/v1/jobs", params={"company": "ACME, Inc."}))) == acme
    assert set(ids(c.get("/v1/jobs", params={"company": "glob"}))) == jobs_for(
        index, "g1", "g2", "g3"
    )
    assert ids(c.get("/v1/jobs", params={"company": "initech"})) == []


def test_location_filter(index: dict[str, int]) -> None:
    c = client()
    london = jobs_for(index, "a1", "a3", "g2", "g3")
    assert set(ids(c.get("/v1/jobs", params={"location": "london"}))) == london
    assert set(ids(c.get("/v1/jobs", params={"location": "LONDON"}))) == london
    assert ids(c.get("/v1/jobs", params={"location": "dublin"})) == [index["g3"]]  # 2nd location
    assert ids(c.get("/v1/jobs", params={"location": "100%_"})) == []  # wildcards are literal


def test_filters_combine(index: dict[str, int]) -> None:
    c = client()
    params = {"q": "engineer", "company": "globex", "location": "london"}
    assert ids(c.get("/v1/jobs", params=params)) == [index["g3"]]


def test_paging_returns_every_result_once_in_order(index: dict[str, int]) -> None:
    c = client()
    everything = ids(c.get("/v1/jobs", params={"limit": 100}))
    assert set(everything) == jobs_for(index, *OPEN)
    # Newest first: posted date, else first seen (g2 has no date, first seen today).
    assert everything[:3] == [index["g2"], index["g1"], index["a1"]]
    for limit in (1, 2, 3):
        assert all_pages(c, {}, limit) == everything

    ranked = ids(c.get("/v1/jobs", params={"q": "engineer", "limit": 100}))
    assert all_pages(c, {"q": "engineer"}, 2) == ranked
    london = ids(c.get("/v1/jobs", params={"location": "london", "limit": 100}))
    assert all_pages(c, {"location": "london"}, 1) == london
    acme = ids(c.get("/v1/jobs", params={"company": "acme", "limit": 100}))
    assert all_pages(c, {"company": "acme"}, 3) == acme


def test_bad_cursors_are_rejected(index: dict[str, int]) -> None:
    c = client()
    cursor = c.get("/v1/jobs", params={"limit": 1}).json()["next_cursor"]
    other = c.get("/v1/jobs", params={"limit": 1, "location": "london", "cursor": cursor})
    assert other.status_code == 400 and "different search" in other.json()["detail"]
    assert c.get("/v1/jobs", params={"cursor": "nonsense"}).status_code == 400
    assert c.get("/v1/jobs", params={"limit": 0}).status_code == 422
    assert c.get("/v1/jobs", params={"limit": 101}).status_code == 422


# --- other filters and endpoints -----------------------------------------------------


def test_other_filters(index: dict[str, int]) -> None:
    c = client()
    assert ids(c.get("/v1/jobs", params={"status": "closed"})) == [index["a5"]]
    assert len(ids(c.get("/v1/jobs", params={"status": "all", "limit": 100}))) == len(POSTINGS)
    assert ids(c.get("/v1/jobs", params={"remote": "remote"})) == [index["a4"]]
    assert ids(c.get("/v1/jobs", params={"employment_type": "full_time"})) == [index["g1"]]
    assert set(ids(c.get("/v1/jobs", params={"platform": "lever"}))) == jobs_for(
        index, "g1", "g2", "g3"
    )
    assert set(ids(c.get("/v1/jobs", params={"posted_after": "2026-11-09"}))) == jobs_for(
        index, "a1", "a2", "g1"
    )
    assert c.get("/v1/jobs", params={"remote": "sometimes"}).status_code == 422


def test_job_detail(index: dict[str, int]) -> None:
    c = client()
    job = c.get(f"/v1/jobs/{index['a4']}").json()
    assert job["title"] == "Backend Engineer"
    assert job["company"]["name"] == "Acme, Inc."
    assert job["salary"] == {"min": 150000.0, "max": 190000.0, "currency": "USD", "period": "year"}
    assert job["remote"] == "remote" and job["platform"] == "greenhouse"
    assert job["apply_url"] == "https://example.com/jobs/a4/apply"
    assert [s["source"] for s in job["sources"]] == ["acme"]
    assert job["description_text"] == "Build things."
    assert c.get("/v1/jobs/999999").status_code == 404


def test_companies(index: dict[str, int]) -> None:
    c = client()
    items = c.get("/v1/companies").json()["items"]
    assert [(i["name"], i["open_jobs"]) for i in items] == [("Acme, Inc.", 4), ("Globex", 3)]
    first = c.get("/v1/companies", params={"limit": 1}).json()
    second = c.get("/v1/companies", params={"limit": 1, "cursor": first["next_cursor"]}).json()
    assert [i["name"] for i in first["items"] + second["items"]] == ["Acme, Inc.", "Globex"]
    assert second["next_cursor"] is None
    assert [i["name"] for i in c.get("/v1/companies", params={"q": "glo"}).json()["items"]] == [
        "Globex"
    ]


def test_stats_count_jobs_and_companies(index: dict[str, int]) -> None:
    stats = client().get("/v1/stats").json()
    assert (stats["open_jobs"], stats["companies"], stats["open_postings"]) == (7, 2, 7)


def test_public_search_and_job_pages(index: dict[str, int]) -> None:
    c = client()
    html = c.get("/", params={"q": "backend engineer"}).text
    assert "Senior Backend Engineer" in html and "Product Designer" not in html
    assert f'href="/jobs/{index["a1"]}"' in html

    first = c.get("/").text
    assert "Next page" not in first  # 7 results, page size 20
    with session_scope() as session:
        session.get(Posting, _posting_id(session, "a3")).description_text = "<script>x</script>"
    page = c.get(f"/jobs/{index['a3']}").text
    assert "&lt;script&gt;" in page and "<script>x" not in page
    assert c.get("/jobs/999999").status_code == 404
    assert "expired" in c.get("/", params={"cursor": "junk"}).text


def _posting_id(session, external_id: str) -> int:
    return session.scalar(select(Posting.id).where(Posting.external_id == external_id))


# --- jobs follow postings ------------------------------------------------------------


async def test_pipeline_keeps_jobs_in_step(db: str) -> None:
    listing = fixture_jobs(4)
    board = FakeGreenhouse(listing)
    source_id = add_source("greenhouse", "discord")
    await board.run(source_id)
    c = client()
    assert len(ids(c.get("/v1/jobs"))) == 4

    retitled = listing[0]
    retitled["title"] = "Principal Wizard"
    retitled["updated_at"] = "2026-11-21T10:00:00-05:00"
    board.jobs = listing[:3]  # the fourth goes missing
    await board.run(source_id)
    assert len(ids(c.get("/v1/jobs", params={"q": "wizard"}))) == 1
    await board.run(source_id)  # second miss closes it, and its job
    assert len(ids(c.get("/v1/jobs"))) == 3
    assert len(ids(c.get("/v1/jobs", params={"status": "closed"}))) == 1


def test_closing_the_last_posting_closes_the_job(index: dict[str, int]) -> None:
    with session_scope() as session:
        posting_id = _posting_id(session, "g2")
        run = Run(source_id=session.get(Posting, posting_id).source_id, status="ok")
        session.add(run)
        session.flush()
        close_postings(session, [posting_id], run_id=run.id, now=d(20))
    c = client()
    assert index["g2"] not in ids(c.get("/v1/jobs", params={"limit": 100}))
    assert c.get(f"/v1/jobs/{index['g2']}").json()["status"] == "closed"


# --- adding sources --------------------------------------------------------------------


def test_post_source_needs_the_admin_token(db: str, monkeypatch: pytest.MonkeyPatch) -> None:
    c = client()
    body = {"url": "https://job-boards.greenhouse.io/discord", "company_name": "Discord"}
    monkeypatch.delenv("INDEXER_ADMIN_TOKEN", raising=False)
    assert c.post("/v1/sources", json=body).status_code == 403

    monkeypatch.setenv("INDEXER_ADMIN_TOKEN", "s3cret")
    assert c.post("/v1/sources", json=body).status_code == 401
    wrong = {"Authorization": "Bearer nope"}
    assert c.post("/v1/sources", json=body, headers=wrong).status_code == 401

    auth = {"Authorization": "Bearer s3cret"}
    created = c.post("/v1/sources", json=body, headers=auth)
    assert created.status_code == 201, created.text
    source = created.json()["source"]
    assert (source["platform"], source["identifier"], source["company_name"]) == (
        "greenhouse",
        "discord",
        "Discord",
    )
    again = c.post("/v1/sources", json=body, headers=auth)
    assert again.status_code == 200 and again.json()["created"] is False

    unknown = {"url": "https://careers.example.com/jobs"}
    assert c.post("/v1/sources", json=unknown, headers=auth).status_code == 422
    assert c.post("/v1/sources", json={"url": "ftp://x"}, headers=auth).status_code == 422


def test_exclusions_do_not_flatten_relevance(index: dict[str, int]) -> None:
    from indexer.search import rank_query_text

    assert rank_query_text('engineer -senior -"data scientist" lead') == "engineer   lead"
    assert rank_query_text("-backend") == ""
    found = client().get("/v1/jobs", params={"q": "engineer -backend"}).json()["items"]
    assert [i["id"] for i in found][-1] == index["a3"]  # description-only match still last
    assert all(i["score"] > 0 for i in found)


def test_company_key() -> None:
    assert company_key("Stripe, Inc.") == company_key("stripe") == "stripe"
    assert company_key("Société Générale S.A.") == "societe generale"
    assert company_key("Johnson & Johnson") == "johnson and johnson"
    assert company_key("Holdings Ltd Ltd") == "holdings"
    assert company_key("Inc") == "inc"  # a lone suffix is kept
    assert company_key("Booking.com") == "booking com"
