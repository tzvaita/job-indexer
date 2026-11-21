"""Deduplication inside the index: postings of one opening share a job (build step 6)."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from indexer.connectors.base import SourceRef
from indexer.db import session_scope
from indexer.jobs import sync_jobs
from indexer.models import Job, Posting
from indexer.sources import upsert_source
from tests.test_dashboard import _posting

DESC = (
    "We are hiring a backend engineer to build payment systems. You will design APIs, "
    "own reliability, mentor engineers and work with product on the roadmap for payments "
    "across Europe. Python, Postgres and Kubernetes experience helps."
)


def sources() -> tuple[int, int, int]:
    with session_scope() as session:
        a = upsert_source(session, SourceRef("greenhouse", "acme"), company_name="Acme")
        b = upsert_source(session, SourceRef("lever", "acme"), company_name="Acme")
        c = upsert_source(session, SourceRef("ashby", "acme"), company_name="Acme")
        return a, b, c


def add(source: int, ext: str, **fields) -> int:
    values = {
        "company": "Acme Inc.",
        "description_text": DESC,
        "description_html": f"<p>{DESC}</p>",
    }
    values.update(fields)
    with session_scope() as session:
        p = _posting(source, ext, **values)
        session.add(p)
        session.flush()
        sync_jobs(session, [p.id])
        return p.id


def job_of(posting_id: int) -> int:
    with session_scope() as session:
        return session.get(Posting, posting_id).job_id


def jobs_count() -> int:
    with session_scope() as session:
        return session.scalar(select(func.count()).select_from(Job))


def test_same_opening_on_two_platforms_is_one_job(db: str) -> None:
    a, b, _ = sources()
    first = add(a, "gh1", title="Backend Engineer (m/w/d)", location="Berlin, Germany")
    second = add(b, "lv1", title="Backend Engineer", location="Berlin")
    assert job_of(first) == job_of(second) and jobs_count() == 1

    from indexer.api.app import app

    job = TestClient(app).get(f"/v1/jobs/{job_of(first)}").json()
    assert sorted(s["platform"] for s in job["sources"]) == ["greenhouse", "lever"]
    assert job["platform"] == "lever"  # primary: the most recently seen posting


def test_same_title_in_two_cities_is_two_jobs(db: str) -> None:
    a, b, _ = sources()
    add(a, "gh1", title="Backend Engineer", location="Berlin")
    add(b, "lv1", title="Backend Engineer", location="Lisbon")
    assert jobs_count() == 2


def test_apply_url_and_requisition_rules(db: str) -> None:
    a, b, c = sources()
    shared = "https://acme.example/careers/apply?job=42"
    one = add(a, "gh1", title="Platform Lead", apply_url=shared, description_text="x " * 50)
    two = add(c, "as1", title="Lead, Platform", apply_url=shared, description_text="y " * 50)
    assert job_of(one) == job_of(two)  # same apply URL, different wording

    three = add(a, "gh2", title="Data Analyst", requisition_id="REQ-7", location="Paris")
    four = add(b, "lv2", title="Senior Data Analyst", requisition_id="REQ-7", location="Remote")
    assert job_of(three) == job_of(four)  # same company and requisition


def test_generic_apply_url_does_not_merge(db: str) -> None:
    a, b, _ = sources()
    generic = "https://acme.example/careers"
    add(a, "gh1", title="Designer", apply_url=generic, location="Oslo")
    add(a, "gh2", title="Recruiter", apply_url=generic, location="Oslo")  # shared in source
    add(b, "lv1", title="Accountant", apply_url=generic, location="Rome")
    assert jobs_count() == 3


def test_a_changed_posting_that_no_longer_matches_splits_off(db: str) -> None:
    a, b, _ = sources()
    first = add(a, "gh1", title="Backend Engineer", location="Berlin")
    second = add(b, "lv1", title="Backend Engineer", location="Berlin")
    assert job_of(first) == job_of(second)
    with session_scope() as session:
        p = session.get(Posting, second)
        p.title = "Frontend Engineer"
        p.description_text = "Completely different work on design systems and accessibility."
        session.flush()
        sync_jobs(session, [second])
    assert job_of(first) != job_of(second)
    assert jobs_count() == 2


def test_duplicates_page(db: str) -> None:
    from indexer.api.app import app

    a, b, _ = sources()
    add(a, "gh1", title="Backend Engineer", location="Berlin")
    add(b, "lv1", title="Backend Engineer", location="Berlin")
    add(a, "gh2", title="Designer", location="Oslo")
    add(b, "lv2", title="Designer", location="Rome")
    html = TestClient(app).get("/dashboard/duplicates").text
    assert "greenhouse:acme · Berlin" in html and "lever:acme · Berlin" in html
    assert "different places" in html
