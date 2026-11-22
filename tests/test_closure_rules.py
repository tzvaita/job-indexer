"""Closure rules and safety checks (CLAUDE.md section 8). Build step 3's "done when":
a simulated outage closes nothing; a removed job closes after two clean runs.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from indexer.closures import release_held_closures
from indexer.db import session_scope
from indexer.models import Alert, FetchFailure, PostingChange, Run, Source
from tests.test_pipeline import FakeGreenhouse, add_source, load, postings


def jobs(n: int = 10) -> list[dict]:
    return copy.deepcopy(load("greenhouse/discord_jobs.json")["jobs"][:n])


def last_run() -> Run:
    with session_scope() as session:
        return session.scalars(select(Run).order_by(Run.id.desc())).first()


def alerts() -> list[Alert]:
    with session_scope() as session:
        return list(session.scalars(select(Alert).order_by(Alert.id)).all())


def status_changes(external_id: str) -> list[tuple[str, str]]:
    with session_scope() as session:
        from indexer.models import Posting

        rows = session.execute(
            select(PostingChange.old_value, PostingChange.new_value)
            .join(Posting)
            .where(Posting.external_id == external_id, PostingChange.field == "status")
            .order_by(PostingChange.id)
        ).all()
        return [tuple(r) for r in rows]


async def test_removed_job_closes_after_two_clean_runs_and_reopens(db: str) -> None:
    listing = jobs()
    gone = listing[3]
    gid = str(gone["id"])
    board = FakeGreenhouse(listing)
    source_id = add_source("greenhouse", "discord")
    await board.run(source_id)

    board.jobs = [j for j in listing if j is not gone]
    r2 = await board.run(source_id)
    p = postings(source_id)[gid]
    assert (r2.missing, r2.closed, p.status, p.missed_runs) == (1, 0, "open", 1)

    r3 = await board.run(source_id)
    p = postings(source_id)[gid]
    assert (r3.missing, r3.closed, p.status, p.missed_runs) == (1, 1, "closed", 2)
    assert p.closed_at is not None
    assert last_run().closed_count == 1
    assert status_changes(gid) == [("open", "closed")]
    # Everything else is untouched.
    assert {e: q.status for e, q in postings(source_id).items() if e != gid} == {
        str(j["id"]): "open" for j in listing if j is not gone
    }

    # It comes back: reopened and logged, misses reset.
    board.jobs = listing
    r4 = await board.run(source_id)
    p = postings(source_id)[gid]
    assert (r4.reopened, p.status, p.closed_at, p.missed_runs) == (1, "open", None, 0)
    assert last_run().reopened_count == 1
    assert status_changes(gid) == [("open", "closed"), ("closed", "open")]


async def test_one_miss_then_back_resets_the_count(db: str) -> None:
    listing = jobs()
    gid = str(listing[0]["id"])
    board = FakeGreenhouse(listing)
    source_id = add_source("greenhouse", "discord")
    await board.run(source_id)
    board.jobs = listing[1:]
    await board.run(source_id)
    board.jobs = listing
    await board.run(source_id)
    board.jobs = listing[1:]
    await board.run(source_id)  # missed again, but not twice in a row
    p = postings(source_id)[gid]
    assert (p.status, p.missed_runs) == ("open", 1)


async def test_simulated_outage_closes_nothing(db: str) -> None:
    listing = jobs()
    board = FakeGreenhouse(listing)
    source_id = add_source("greenhouse", "discord")
    await board.run(source_id)
    before = postings(source_id)

    board.fail_list = True
    next_runs = []
    for _ in range(3):
        started = datetime.now(UTC)
        result = await board.run(source_id)
        assert result.status == "failed"
        with session_scope() as session:
            source = session.get(Source, source_id)
            next_runs.append(source.next_run_at - started)
    # Backoff doubles: about 15, 30 and 60 minutes.
    assert [round(d / timedelta(minutes=1)) for d in next_runs] == [15, 30, 60]

    after = postings(source_id)
    for ext, p in after.items():
        assert (p.status, p.missed_runs, p.last_checked_at) == (
            "open",
            0,
            before[ext].last_checked_at,
        )
    with session_scope() as session:
        assert session.get(Source, source_id).consecutive_failures == 3
        failures = session.scalars(select(FetchFailure)).all()
        assert len(failures) == 3 and {f.http_status for f in failures} == {503}
        assert all(f.source_id == source_id for f in failures)
    [alert] = alerts()
    assert (alert.type, alert.status, alert.details["consecutive_failures"]) == (
        "repeated_failures",
        "open",
        3,
    )

    # Back up, with one job really gone: first clean run counts a miss, closes nothing,
    # and resolves the failure alert.
    board.fail_list = False
    board.jobs = listing[1:]
    r = await board.run(source_id)
    assert (r.status, r.missing, r.closed) == ("ok", 1, 0)
    [alert] = alerts()
    assert alert.status == "resolved"
    with session_scope() as session:
        source = session.get(Source, source_id)
        assert source.consecutive_failures == 0
        assert source.next_run_at - datetime.now(UTC) > timedelta(hours=11)


async def test_partial_runs_close_nothing(db: str) -> None:
    listing = jobs()
    board = FakeGreenhouse(listing)
    source_id = add_source("greenhouse", "discord")
    await board.run(source_id)

    board.jobs = listing[1:]
    new = copy.deepcopy(listing[0])
    new["id"] = 999
    board.jobs.append(new)
    board.fail_detail_ids = {"999"}  # a new job whose detail fails makes the run partial
    for _ in range(2):
        r = await board.run(source_id)
        assert (r.status, r.closed) == ("partial", 0)
    p = postings(source_id)[str(listing[0]["id"])]
    assert (p.status, p.missed_runs) == ("open", 0)


async def test_zero_results_holds_closures_until_released(db: str) -> None:
    listing = jobs()
    board = FakeGreenhouse(listing)
    source_id = add_source("greenhouse", "discord")
    await board.run(source_id)

    board.jobs = []
    for _ in range(2):
        r = await board.run(source_id)
        assert (r.status, r.closed, r.closures_held) == ("ok", 0, "zero_results")
    assert last_run().closures_held
    assert {p.status for p in postings(source_id).values()} == {"open"}
    [alert] = alerts()
    assert (alert.type, alert.count, alert.details["open_before"]) == ("zero_results", 2, 10)

    with session_scope() as session:
        closed = release_held_closures(session, alert.id, "board really emptied")
    assert closed == 10
    assert {p.status for p in postings(source_id).values()} == {"closed"}
    [alert] = alerts()
    assert alert.status == "resolved" and alert.note == "board really emptied"


async def test_big_drop_holds_closures_and_release_needs_latest_run(db: str) -> None:
    listing = jobs()
    board = FakeGreenhouse(listing)
    source_id = add_source("greenhouse", "discord")
    await board.run(source_id)

    board.jobs = listing[:5]  # half gone
    for _ in range(2):
        r = await board.run(source_id)
        assert (r.missing, r.closed, r.closures_held) == (5, 0, "listing_drop")
    assert sum(p.status == "open" for p in postings(source_id).values()) == 10
    [alert] = alerts()
    assert alert.details == {"open_before": 10, "listed": 5, "missing": 5, "would_close": 5}

    # A later run with everything back: releasing the old alert is refused.
    board.jobs = listing
    await board.run(source_id)
    with session_scope() as session, pytest.raises(ValueError, match="latest complete run"):
        release_held_closures(session, alert.id)


async def test_drop_at_threshold_is_not_held(db: str) -> None:
    listing = jobs()
    board = FakeGreenhouse(listing)
    source_id = add_source("greenhouse", "discord")
    await board.run(source_id)
    board.jobs = listing[4:]  # 4 of 10 missing: exactly 40%, not more
    await board.run(source_id)
    r = await board.run(source_id)
    assert (r.closed, r.closures_held) == (4, None)
    assert alerts() == []


async def test_coverage_drop_raises_alert(db: str) -> None:
    listing = jobs(12)
    board = FakeGreenhouse(listing)
    source_id = add_source("greenhouse", "discord")
    await board.run(source_id)

    # Every job edited, and the pay ranges are gone from the detail endpoint.
    for j in listing:
        j["updated_at"] = "2026-11-21T09:00:00-05:00"
    board.detail = load("greenhouse/discord_job_8933480002_nopay.json")
    r = await board.run(source_id)
    assert r.status == "ok"
    [alert] = alerts()
    assert alert.type == "coverage_drop"
    assert alert.details["fields"]["salary"] == {"previous": 1.0, "current": 0.0}


async def test_an_invalid_posting_does_not_block_closures(db: str) -> None:
    listing = jobs()
    listing[5]["title"] = ""  # published without a title: fails validation
    gone = listing[0]
    board = FakeGreenhouse(listing)
    source_id = add_source("greenhouse", "discord")
    r1 = await board.run(source_id)
    assert (r1.status, len(r1.invalid)) == ("ok", 1)
    assert last_run().invalid_count == 1

    board.jobs = [j for j in listing if j is not gone]
    await board.run(source_id)
    r3 = await board.run(source_id)
    assert (r3.status, r3.closed) == ("ok", 1)
    assert postings(source_id)[str(gone["id"])].status == "closed"


async def test_a_listed_job_whose_page_says_it_is_over_closes_after_two_runs(
    db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CLAUDE.md section 8, rule 4: still in the listing (a board's sitemap), but its own
    page says it's over (validThrough past, markup removed). It counts as missing, so it
    closes only after two clean runs, like a job that left the listing."""
    from indexer.connectors.greenhouse import GreenhouseConnector

    listing = jobs()
    gid = str(listing[3]["id"])
    over: set[str] = set()
    monkeypatch.setattr(GreenhouseConnector, "is_gone", lambda self, raw: raw.external_id in over)
    board = FakeGreenhouse(listing)
    source_id = add_source("greenhouse", "discord")
    await board.run(source_id)

    over.add(gid)
    r2 = await board.run(source_id)
    assert (r2.gone, r2.missing, r2.closed) == (1, 1, 0)
    assert postings(source_id)[gid].status == "open"
    r3 = await board.run(source_id)
    assert (r3.gone, r3.missing, r3.closed) == (1, 1, 1)
    assert postings(source_id)[gid].status == "closed"
