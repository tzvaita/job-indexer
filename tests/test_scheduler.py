"""Scheduler: leasing due sources, queueing, stalled runs, the refresh task, shared limits."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta

import yaml
from procrastinate import testing
from sqlalchemy import select, update

from indexer import scheduler
from indexer.connectors.base import SourceRef
from indexer.db import get_engine, session_scope
from indexer.models import Alert, HostRateLimit, Run, Source
from indexer.seeding import seed_database
from indexer.sources import upsert_source
from indexer.transport.ratelimit import PostgresRateLimiter
from tests.conftest import ROOT
from tests.test_closure_rules import jobs
from tests.test_pipeline import FakeGreenhouse, add_source, postings


def _sources(now: datetime) -> dict[str, int]:
    with session_scope() as session:
        ids = {
            name: upsert_source(session, SourceRef("greenhouse", name))
            for name in ("never", "past", "future", "inactive")
        }
        session.execute(
            update(Source).where(Source.id == ids["past"]).values(next_run_at=now - timedelta(1))
        )
        session.execute(
            update(Source)
            .where(Source.id == ids["future"])
            .values(next_run_at=now + timedelta(hours=1))
        )
        session.execute(update(Source).where(Source.id == ids["inactive"]).values(active=False))
    return ids


def test_claim_due_sources_leases_them(db: str) -> None:
    now = datetime.now(UTC)
    ids = _sources(now)
    with session_scope() as session:
        claimed = scheduler.claim_due_sources(session, now)
    assert sorted(claimed) == sorted([ids["never"], ids["past"]])
    with session_scope() as session:
        leased = session.get(Source, ids["never"]).next_run_at
        assert leased - now == timedelta(hours=12)
        assert scheduler.claim_due_sources(session, now) == []  # leased, not due again


async def test_enqueue_due_queues_one_job_per_source(db: str) -> None:
    ids = _sources(datetime.now(UTC))
    connector = testing.InMemoryConnector()
    with scheduler.app.replace_connector(connector) as app:
        queued = await scheduler.enqueue_due(app)
        assert sorted(queued) == sorted([ids["never"], ids["past"]])
        jobs_ = list(connector.jobs.values())
        assert {j["task_name"] for j in jobs_} == {"refresh_source"}
        assert {j["queueing_lock"] for j in jobs_} == {f"source:{i}" for i in queued}
        # Both are Greenhouse slugs without a URL: one lock, so they take turns.
        assert {j["lock"] for j in jobs_} == {"platform:greenhouse"}

        # Due again while its job still waits: the queueing lock skips it.
        with session_scope() as session:
            session.execute(
                update(Source).where(Source.id == ids["never"]).values(next_run_at=None)
            )
        assert await scheduler.enqueue_due(app) == []
        assert len(connector.jobs) == 2


def test_run_lock_is_the_hosts_rate_limit_unit() -> None:
    lock = scheduler.run_lock
    # Tenants behind one front end share one lock, as they share one request budget.
    assert (
        lock("workday", "kone.wd3/careers", "https://kone.wd3.myworkdayjobs.com/careers")
        == (lock("workday", "ups.wd5/ups", "https://ups.wd5.myworkdayjobs.com/ups"))
        == "host:myworkdayjobs.com"
    )
    # Custom-domain sources without a URL: the host leads the identifier.
    assert lock("phenom", "joining.bouygues.com/global/en", None) == "host:bouygues.com"
    assert lock("successfactors", "jobs.gxo.com", None) == "host:gxo.com"
    assert lock("eightfold", "micron.eightfold.ai", None) == "host:eightfold.ai"
    # A bare slug: the platform stands in for its host.
    assert lock("greenhouse", "stripe", None) == "platform:greenhouse"


async def test_runs_at_one_host_take_turns(db: str) -> None:
    """Two sources at one host get one lock; a source at another host its own."""
    with session_scope() as session:
        a = upsert_source(session, SourceRef("eightfold", "micron.eightfold.ai"))
        b = upsert_source(session, SourceRef("eightfold", "citi.eightfold.ai"))
        c = upsert_source(session, SourceRef("lever", "zoox"), url="https://jobs.lever.co/zoox")
    connector = testing.InMemoryConnector()
    with scheduler.app.replace_connector(connector) as app:
        assert sorted(await scheduler.enqueue_due(app)) == sorted([a, b, c])
        locks = {j["args"]["source_id"]: j["lock"] for j in connector.jobs.values()}
    assert locks == {a: "host:eightfold.ai", b: "host:eightfold.ai", c: "host:lever.co"}


def test_reap_stalled_runs(db: str) -> None:
    source_id = add_source("greenhouse", "discord")
    now = datetime.now(UTC)
    with session_scope() as session:
        old = Run(source_id=source_id, status="running", started_at=now - timedelta(hours=3))
        recent = Run(source_id=source_id, status="running", started_at=now - timedelta(minutes=5))
        session.add_all([old, recent])
        session.flush()
        old_id, recent_id = old.id, recent.id
    with session_scope() as session:
        assert scheduler.reap_stalled_runs(session, now) == [old_id]
    with session_scope() as session:
        assert session.get(Run, old_id).status == "failed"
        assert session.get(Run, old_id).error_class == "StalledRun"
        assert session.get(Run, recent_id).status == "running"
        assert session.get(Source, source_id).consecutive_failures == 1
        assert session.scalars(select(Alert.type)).all() == ["stalled_run"]


async def test_refresh_source_task_runs_the_pipeline(db: str, monkeypatch) -> None:
    board = FakeGreenhouse(jobs(3))
    source_id = add_source("greenhouse", "discord")
    monkeypatch.setattr(scheduler, "make_fetch_context", lambda connector, **_: board.ctx())
    await scheduler.refresh_source(source_id=source_id)
    assert len(postings(source_id)) == 3
    with session_scope() as session:
        run = session.scalars(select(Run)).one()
        assert (run.status, run.new_count) == ("ok", 3)
        assert session.get(Source, source_id).next_run_at > datetime.now(UTC) + timedelta(hours=11)


async def test_postgres_rate_limiter_is_shared(db: str) -> None:
    # Two limiters (think: two workers) at 10 requests/s for one host: 6 requests
    # between them need at least 0.5 s. Another host is not slowed down.
    a = PostgresRateLimiter(get_engine, 10)
    b = PostgresRateLimiter(get_engine, 10)
    start = time.monotonic()
    await asyncio.gather(*(lim.acquire("example.com") for lim in (a, b, a, b, a, b)))
    assert time.monotonic() - start >= 0.45

    start = time.monotonic()
    await a.acquire("other.example.com")
    assert time.monotonic() - start < 0.2
    with session_scope() as session:
        hosts = set(session.scalars(select(HostRateLimit.host)).all())
    assert hosts == {"example.com", "other.example.com"}


def test_seed_spreads_new_sources_over_the_interval(db: str) -> None:
    list(seed_database([ROOT / "seeds" / "lever.yaml"]))
    now = datetime.now(UTC)
    with session_scope() as session:
        times = session.scalars(select(Source.next_run_at)).all()
    n = len(yaml.safe_load((ROOT / "seeds" / "lever.yaml").read_text())["sources"])
    assert len(times) == n
    assert all(now - timedelta(minutes=1) <= t <= now + timedelta(hours=12) for t in times)
    assert len(set(times)) == n

    # Seeding again leaves existing schedules alone.
    list(seed_database([ROOT / "seeds" / "lever.yaml"]))
    with session_scope() as session:
        assert sorted(session.scalars(select(Source.next_run_at)).all()) == sorted(times)


async def test_missing_connector_is_a_recorded_failed_run(db: str, monkeypatch) -> None:
    from indexer.connectors import CONNECTORS

    source_id = add_source("greenhouse", "discord")
    monkeypatch.delitem(CONNECTORS, "greenhouse")  # a worker built before the connector
    await scheduler.refresh_source(source_id=source_id)
    with session_scope() as session:
        run = session.scalars(select(Run)).one()
        assert (run.status, run.error_class) == ("failed", "NoConnector")
        source = session.get(Source, source_id)
        assert source.consecutive_failures == 1
        assert source.next_run_at < datetime.now(UTC) + timedelta(minutes=16)  # backoff


def test_the_manager_has_its_own_worker_and_lock(monkeypatch) -> None:
    """Long source runs must never hold the slot the manager needs (seen 2026-11-22)."""
    assert scheduler.manager.queueing_lock == "manager"
    started: list[dict] = []

    async def fake_run_worker_async(**kwargs) -> None:
        started.append(kwargs)

    class FakeOpen:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(scheduler.app, "run_worker_async", fake_run_worker_async)
    monkeypatch.setattr(scheduler.app, "open_async", lambda: FakeOpen())
    asyncio.run(scheduler.run_workers(4, browser_concurrency=2))
    queues = {tuple(w["queues"]): w["concurrency"] for w in started}
    assert queues == {
        (scheduler.MANAGER_QUEUE,): 1,
        (scheduler.SOURCES_QUEUE,): 4,
        (scheduler.BROWSER_QUEUE,): 2,  # browser runs never take a source slot
    }
