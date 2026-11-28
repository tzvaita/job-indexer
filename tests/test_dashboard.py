"""Dashboard v1 (build step 2): overview, field coverage, platform page, runs.

Done-when check: coverage and a sample record with a missing field are visible.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from indexer.catalogue import CATALOGUE, GROUPS
from indexer.connectors import CONNECTORS
from indexer.connectors.base import SourceRef
from indexer.db import session_scope
from indexer.models import Platform, Posting, Run
from indexer.sources import sync_catalogue, upsert_platform, upsert_source
from indexer.web import dashboard
from indexer.web.routes import _pct

# --- no database ---------------------------------------------------------------------


def test_catalogue_has_the_78_platforms() -> None:
    assert len(CATALOGUE) == 78
    assert len({p.slug for p in CATALOGUE}) == 78
    counts = {g: sum(p.group == g for p in CATALOGUE) for g in GROUPS}
    assert counts == {"A1": 16, "A2": 16, "B": 15, "C": 11, "D": 20}
    assert all(p.kind == ("board" if p.group == "D" else "ats") for p in CATALOGUE)
    slugs = {p.slug for p in CATALOGUE}
    assert set(CONNECTORS) <= slugs  # every connector is a catalogue platform


def test_judge_follows_missing_field_rules() -> None:
    f = dashboard.FIELDS_BY_KEY
    assert dashboard.judge(f["location"], 1.0, {}) == "good"
    assert dashboard.judge(f["location"], 0.999, {}) == "bad"
    assert dashboard.judge(f["salary"], 0.4, {"salary": True}) == "scale"
    assert dashboard.judge(f["salary"], 0.0, {"salary": True}) == "warn"
    assert dashboard.judge(f["salary"], 0.0, {"salary": False}) == "na"
    assert dashboard.judge(f["remote"], 0.3, {}) == "na"
    assert dashboard.judge(f["salary"], None, {"salary": True}) == "empty"


def test_percent_never_rounds_a_gap_away() -> None:
    assert _pct(1.0) == "100%"
    assert _pct(0.996) == ">99%"
    assert _pct(0.004) == "<1%"
    assert _pct(0.0) == "0%"
    assert _pct(0.5) == "50%"
    assert _pct(None) == "–"
    assert _pct(0.3333, 1) == "33.3%"


# --- database ------------------------------------------------------------------------


def _posting(source_id: int, ext: str, **overrides) -> Posting:
    values = dict(
        source_id=source_id,
        external_id=ext,
        source_url=f"https://example.com/jobs/{ext}",
        apply_url=f"https://example.com/jobs/{ext}/apply",
        title=f"Engineer {ext}",
        company="Example",
        description_html="<p>Build things.</p>",
        description_text="Build things.",
        location="London",
        posted_at=datetime(2026, 11, 1, tzinfo=UTC),
        requisition_id=f"R-{ext}",
        content_hash=ext.ljust(64, "0"),
        status="open",
    )
    values.update(overrides)
    return Posting(**values)


def _coverage(salary: float) -> dict[str, float]:
    cov = {k: 1.0 for k in dashboard.FIELDS_BY_KEY if k != "description"}
    cov |= {"description_html": 1.0, "description_text": 1.0, "salary": salary}
    cov |= {"employment_type": 0.0, "remote": 0.0}
    return cov


@pytest.fixture
def populated(db: str) -> dict[str, int]:
    """Greenhouse with two sources (one healthy, one failing), Lever with one never run."""
    now = datetime.now(UTC)
    with session_scope() as session:
        sync_catalogue(session)
        a = upsert_source(session, SourceRef("greenhouse", "alpha"), company_name="Alpha")
        b = upsert_source(session, SourceRef("greenhouse", "beta"), company_name="Beta")
        upsert_source(session, SourceRef("lever", "gamma"), company_name="Gamma")

        salary = dict(salary_min=Decimal(100000), salary_max=Decimal(150000), salary_currency="USD")
        session.add_all(
            [
                _posting(a, "a1", **salary),
                _posting(a, "a2", **salary),
                _posting(a, "a3", **salary),
                _posting(a, "a4"),  # no salary
                _posting(a, "a5", status="closed"),  # closed: not counted
                _posting(b, "b1"),
                _posting(b, "b2", location=" "),  # required field missing
            ]
        )
        session.add_all(
            [
                Run(
                    source_id=a,
                    status="ok",
                    complete=True,
                    seen_count=4,
                    new_count=4,
                    field_coverage=_coverage(1.0),
                    started_at=now - timedelta(hours=13),
                    finished_at=now - timedelta(hours=13) + timedelta(seconds=3),
                ),
                Run(
                    source_id=a,
                    status="ok",
                    complete=True,
                    seen_count=4,
                    changed_count=1,
                    field_coverage=_coverage(0.75),
                    started_at=now - timedelta(hours=1),
                    finished_at=now - timedelta(hours=1) + timedelta(seconds=2),
                ),
                Run(
                    source_id=b,
                    status="failed",
                    complete=False,
                    error_class="FetchError",
                    error_message="HTTP 503",
                    started_at=now - timedelta(minutes=5),
                    finished_at=now,
                ),
            ]
        )
        session.flush()
        return {"alpha": a, "beta": b}


def test_sync_catalogue_adds_planned_rows_and_keeps_manual_status(db: str) -> None:
    with session_scope() as session:
        assert sync_catalogue(session) == 78
        assert sync_catalogue(session) == 0
        rows = dict(session.execute(select(Platform.slug, Platform.build_status)).all())
    assert len(rows) == 78
    assert {s for s, st in rows.items() if st == "building"} == set(CONNECTORS)
    assert rows["deel"] == "planned"  # group C: built last

    with session_scope() as session:
        session.execute(
            Platform.__table__.update()
            .where(Platform.slug == "greenhouse")
            .values(build_status="live")
        )
    with session_scope() as session:
        upsert_platform(session, "greenhouse")  # a connector refresh must not demote it
        sync_catalogue(session)
        status = session.scalar(select(Platform.build_status).where(Platform.slug == "greenhouse"))
    assert status == "live"


def test_overview_counts(populated: dict[str, int], signed_in: TestClient) -> None:
    with session_scope() as session:
        o = dashboard.overview(session)
    assert o.open_postings == 6
    assert o.sources == 3
    assert (o.runs_24h, o.failed_24h) == (3, 1)
    assert o.failure_rate == pytest.approx(1 / 3)
    assert sorted(s.identifier for s in o.stale) == ["beta", "gamma"]
    assert sum(len(tiles) for _, _, tiles in o.groups) == 78
    assert o.status_counts == {"building": len(CONNECTORS), "planned": 78 - len(CONNECTORS)}

    html = signed_in.get("/dashboard/").text
    assert "33.3%" in html
    assert html.count('class="pf ') == 78
    assert 'href="/dashboard/platforms/workday"' in html


def test_coverage_heatmap(populated: dict[str, int], signed_in: TestClient) -> None:
    with session_scope() as session:
        rows = {r.slug: r for r in dashboard.coverage_matrix(session)}
    assert set(rows) == {"greenhouse"}  # only platforms with open postings
    cells = {c.field.key: c for c in rows["greenhouse"].cells}
    assert rows["greenhouse"].total == 6
    assert (cells["salary"].filled, cells["salary"].judgement) == (3, "scale")
    assert (cells["location"].filled, cells["location"].judgement) == (5, "bad")
    assert cells["title"].judgement == "good"
    assert cells["employment_type"].judgement == "na"  # Greenhouse does not provide it

    html = signed_in.get("/dashboard/coverage").text
    assert 'href="/dashboard/platforms/greenhouse?missing=salary#samples">50%' in html
    assert 'href="/dashboard/platforms/greenhouse?missing=location#samples">83%' in html
    assert 'class="cov bad"' in html


def test_platform_page_shows_missing_fields_and_run_drop(
    populated: dict[str, int], signed_in: TestClient
) -> None:
    client = signed_in

    html = client.get("/dashboard/platforms/greenhouse?missing=salary").text
    assert "3 open postings missing salary" in html
    assert html.count('class="miss-warn"') >= 3  # salary is provided by Greenhouse
    assert "▼ 25.0 pts" in html  # alpha's salary coverage 100% → 75%
    assert "FetchError" in html

    html = client.get("/dashboard/platforms/greenhouse?missing=location").text
    assert "1 open posting missing location" in html
    assert 'class="miss-bad"' in html
    assert "Engineer b2" in html

    with session_scope() as session:
        page = dashboard.platform_page(session, "greenhouse")
    by_id = {s.identifier: s for s in page.sources}
    assert by_id["alpha"].open_postings == 4
    assert by_id["beta"].last_run.status == "failed"
    assert by_id["beta"].last_success_at is None
    salary = next(rc for rc in page.run_coverage if rc.field.key == "salary")
    assert (salary.latest, salary.previous, salary.delta) == (0.75, 1.0, -0.25)

    assert client.get("/dashboard/platforms/ashby").status_code == 200  # planned, no sources
    assert client.get("/dashboard/platforms/nope").status_code == 404
    assert client.get("/dashboard/platforms/greenhouse?missing=nope").status_code == 400


def test_runs_page_filters_and_pages(populated: dict[str, int], signed_in: TestClient) -> None:
    client = signed_in
    html = client.get("/dashboard/runs").text
    assert html.count("<tr>") == 1 + 3  # header + 3 runs
    failed = client.get("/dashboard/runs?status=failed").text
    assert "HTTP 503" in failed and failed.count("<tr>") == 2
    only_alpha = client.get(f"/dashboard/runs?source={populated['alpha']}").text
    assert only_alpha.count("<tr>") == 3

    with session_scope() as session:
        first = dashboard.runs_page(session, limit=2)
        assert len(first.rows) == 2 and first.next_before is not None
        rest = dashboard.runs_page(session, limit=2, before=first.next_before)
        assert len(rest.rows) == 1 and rest.next_before is None
    assert first.rows[0].unchanged is None  # failed run
    assert first.rows[1].unchanged == 3
    assert first.rows[1].duration_s == pytest.approx(2, abs=0.01)


def test_empty_database_pages_render(signed_in: TestClient) -> None:
    client = signed_in
    for path in ("/dashboard/", "/dashboard/coverage", "/dashboard/runs"):
        assert client.get(path).status_code == 200, path


def test_alerts_page_and_overview_count(populated: dict[str, int], signed_in: TestClient) -> None:
    from indexer.alerts import raise_alert, set_status

    with session_scope() as session:
        a = raise_alert(
            session,
            "listing_drop",
            source_id=populated["alpha"],
            details={"open_before": 10, "listed": 5, "missing": 5, "would_close": 5},
        )
        raise_alert(session, "listing_drop", source_id=populated["alpha"])  # bumps the same one
        b = raise_alert(
            session,
            "repeated_failures",
            source_id=populated["beta"],
            details={"consecutive_failures": 3, "last_error": "FetchError"},
        )
        set_status(session, b, "resolved", "fixed upstream")

    client = signed_in
    with session_scope() as session:
        assert dashboard.overview(session).open_alerts == 1
    html = client.get("/dashboard/alerts").text
    assert "listing drop" in html and "repeated failures" not in html
    assert f'<td class="n">{a}</td>' in html
    resolved = client.get("/dashboard/alerts?status=resolved").text
    assert "fixed upstream" in resolved and "listing drop" not in resolved
    assert client.get("/dashboard/alerts?status=bogus").status_code == 400
    assert 'href="/dashboard/alerts"><div class="n">1</div>' in client.get("/dashboard/").text


def test_raise_alert_survives_prepared_statements(populated: dict[str, int]) -> None:
    """Regression: the upsert failed from the 11th run on one connection (generic plan)."""
    from indexer.alerts import raise_alert

    with session_scope() as session:
        alpha = populated["alpha"]
        ids = {raise_alert(session, "listing_drop", source_id=alpha) for _ in range(15)}
        assert len(ids) == 1
        count = session.scalar(text("select count from alerts where id = :id"), {"id": ids.pop()})
    assert count == 15
