"""Scheduling (CLAUDE.md section 8) on Procrastinate.

Procrastinate's periodic schedules are fixed in code, so one periodic `manager` task
runs every minute and does the real scheduling from the database:

1. claim active sources whose `next_run_at` has passed, moving `next_run_at` one
   refresh interval ahead (a lease: if the job is lost, the source comes due again);
2. queue a `refresh_source` job for each, with a queueing lock per source (never two
   waiting) and a lock per rate-limited host (`run_lock`): never two runs at one host at
   once, so a worker slot never waits on a host budget another slot is using, and so
   never two runs of one source;
3. fail runs stuck in `running` (their worker died) and Procrastinate jobs whose worker
   stopped sending heartbeats, so their source lock is released.

The manager has its own worker (one slot) beside the source runs' worker, so long source
runs can never hold every slot and stop scheduling (`run_workers`).

The pipeline sets the real `next_run_at` when a run finishes: one interval after a
success, a backoff after a failure.

Run the worker with `indexer worker`. Rate limits per host are shared through Postgres,
so any number of workers and CLI runs respect one budget per host.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from procrastinate import App, JobContext, PsycopgConnector
from procrastinate.exceptions import AlreadyEnqueued
from procrastinate.jobs import Status
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from indexer.alerts import raise_alert
from indexer.auth import delete_old_counters
from indexer.config import get_settings
from indexer.connectors import get_connector
from indexer.connectors.base import Connector, Transport
from indexer.db import get_engine, session_scope
from indexer.models import Platform, Run, Source
from indexer.pipeline import record_failed_run, record_failure, run_source
from indexer.transport import FetchContext
from indexer.transport.http import rate_key
from indexer.transport.ratelimit import PostgresRateLimiter

log = logging.getLogger(__name__)

SOURCES_QUEUE = "sources"
# Browser runs (rung 5) get their own queue and a small worker (CLAUDE.md section 7).
BROWSER_QUEUE = "browser"
MANAGER_QUEUE = "manager"
# Sources claimed per manager tick; the rest wait for the next minute.
CLAIM_LIMIT = 200
# A run still `running` after this long has lost its worker.
STALLED_RUN_AFTER = timedelta(hours=2)


def _conninfo() -> str:
    """libpq form of DATABASE_URL (drop SQLAlchemy's driver suffix)."""
    url = get_settings().database_url
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


app = App(connector=PsycopgConnector(conninfo=_conninfo()))


def source_transport(connector: Connector, source_id: int | None) -> Transport:
    """The connector's transport with the platform's and the source's configured overrides."""
    if source_id is None:
        return connector.transport
    with session_scope() as session:
        row = session.execute(
            select(Platform.transport, Source.transport_override)
            .join(Source, Source.platform_id == Platform.id)
            .where(Source.id == source_id)
        ).first()
    if row is None:
        return connector.transport
    platform_settings, source_override = row
    return connector.transport.with_overrides(
        (platform_settings or {}).get("override"), source_override
    )


def make_fetch_context(
    connector: Connector,
    *,
    source_id: int | None = None,
    shared_limits: bool = True,
    client: str | None = None,
) -> FetchContext:
    """Fetch context for one run. Database runs share per-host limits through Postgres.
    `client` overrides the configured transport (for trying candidates by hand)."""
    settings = get_settings()
    transport = source_transport(connector, source_id)
    if client:
        transport = transport.with_overrides({"client": client})
    if transport.proxy:
        raise NotImplementedError(f"transport rung {transport.rung} is not built")
    rate = transport.rate_per_host
    return FetchContext(
        user_agent=settings.user_agent,
        rate_per_host=rate,
        timeout=settings.request_timeout,
        transport_rung=transport.rung,
        client=transport.client,
        limiter=PostgresRateLimiter(get_engine, rate) if shared_limits else None,
    )


# --- database side (sync; called from tasks through a thread) ------------------------


def run_lock(platform: str, identifier: str, url: str | None) -> str:
    """The lock a source's runs take: its host's rate-limit unit (`rate_key`).

    Runs at one host share one request budget, so two at once only split it while holding
    two worker slots; long first runs at one platform once held every slot for an hour
    (Eightfold, 2026-11-26). The host comes from the source's URL, else from an identifier
    that starts with a host (custom-domain sources), else the platform stands in for it.
    """
    host = urlsplit(url).netloc if url else ""
    if not host:
        first = identifier.split("/")[0]
        host = first if "." in first else ""
    return f"host:{rate_key(host)}" if host else f"platform:{platform}"


def run_locks(session: Session, source_ids: list[int]) -> dict[int, str]:
    rows = session.execute(
        select(Source.id, Platform.slug, Source.identifier, Source.url)
        .join(Platform)
        .where(Source.id.in_(source_ids))
    )
    return {sid: run_lock(slug, identifier, url) for sid, slug, identifier, url in rows}


def browser_sources(session: Session, source_ids: list[int]) -> set[int]:
    """The sources among `source_ids` whose configured transport is the browser."""
    rows = session.execute(
        select(Source.id, Platform.slug, Platform.transport, Source.transport_override)
        .join(Platform)
        .where(Source.id.in_(source_ids))
    )
    found = set()
    for source_id, slug, platform_override, source_override in rows:
        try:
            connector = get_connector(slug)
        except KeyError:
            continue
        transport = connector.transport.with_overrides(platform_override, source_override)
        if transport.client == "browser":
            found.add(source_id)
    return found


def claim_due_sources(
    session: Session, now: datetime | None = None, limit: int = CLAIM_LIMIT
) -> list[int]:
    """Lease due sources: move their next_run_at one interval ahead and return their ids.

    SKIP LOCKED lets two managers run at once without claiming the same source.
    """
    now = now or datetime.now(UTC)
    due = (
        select(Source.id)
        .where(Source.active, or_(Source.next_run_at.is_(None), Source.next_run_at <= now))
        .order_by(Source.next_run_at.asc().nulls_first(), Source.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    lease = func.make_interval(0, 0, 0, 0, 0, 0, Source.refresh_interval_s)
    return list(
        session.scalars(
            update(Source)
            .where(Source.id.in_(due.scalar_subquery()))
            .values(next_run_at=now + lease)
            .returning(Source.id)
        ).all()
    )


def reap_stalled_runs(session: Session, now: datetime | None = None) -> list[int]:
    """Fail runs stuck in `running`, count them as source failures and alert."""
    now = now or datetime.now(UTC)
    stalled = session.scalars(
        select(Run)
        .where(Run.status == "running", Run.started_at < now - STALLED_RUN_AFTER)
        .with_for_update(skip_locked=True)
    ).all()
    for run in stalled:
        run.status, run.complete = "failed", False
        run.error_class = "StalledRun"
        run.error_message = f"still running after {STALLED_RUN_AFTER}; worker presumed dead"
        run.finished_at = now
        record_failure(session, session.get(Source, run.source_id), run.id, now, "StalledRun")
        raise_alert(
            session,
            "stalled_run",
            source_id=run.source_id,
            run_id=run.id,
            details={"started_at": run.started_at.isoformat()},
        )
    return [r.id for r in stalled]


# --- tasks -------------------------------------------------------------------------------


@app.task(name="refresh_source", queue=SOURCES_QUEUE)
async def refresh_source(source_id: int) -> None:
    """Run one source. Fetch errors become a failed run, never an exception."""
    with session_scope() as session:
        slug = session.scalar(select(Platform.slug).join(Source).where(Source.id == source_id))
    if slug is None:
        log.warning("source %s no longer exists", source_id)
        return
    try:
        connector = get_connector(slug)
    except KeyError as exc:
        # This build has no connector for the platform (e.g. a worker image older than
        # the database's sources). Record it as a failed run so it is seen and retried.
        run_id = record_failed_run(source_id, "NoConnector", str(exc))
        log.error("run %s: %s (rebuild the worker?)", run_id, exc)
        return
    async with make_fetch_context(connector, source_id=source_id) as ctx:
        result = await run_source(source_id, ctx)
    log.info(
        "run %s %s:%s %s new=%s changed=%s missing=%s closed=%s",
        result.run_id,
        result.source.platform,
        result.source.identifier,
        result.status,
        result.new,
        result.changed,
        result.missing,
        result.closed,
    )


async def enqueue_due(target_app: App | None = None) -> list[int]:
    """Claim due sources and queue a refresh job for each. Returns the source ids queued."""
    target_app = target_app or app

    def claim() -> dict[int, tuple[str, str]]:
        with session_scope() as session:
            claimed = claim_due_sources(session)
            locks = run_locks(session, claimed)
            browser = browser_sources(session, claimed)
            return {
                sid: (locks[sid], BROWSER_QUEUE if sid in browser else SOURCES_QUEUE)
                for sid in claimed
            }

    queued = []
    for source_id, (lock, queue) in (await asyncio.to_thread(claim)).items():
        try:
            await target_app.configure_task(
                "refresh_source", lock=lock, queueing_lock=f"source:{source_id}", queue=queue
            ).defer_async(source_id=source_id)
        except AlreadyEnqueued:
            continue  # a job for this source is already waiting
        queued.append(source_id)
    return queued


async def fail_stalled_jobs(target_app: App | None = None) -> list[int]:
    """Fail Procrastinate jobs whose worker stopped heartbeating, freeing their locks."""
    target_app = target_app or app
    failed = []
    for job in await target_app.job_manager.get_stalled_jobs():
        await target_app.job_manager.finish_job_by_id_async(
            job.id, status=Status.FAILED, delete_job=False
        )
        failed.append(job.id)
    return failed


@app.periodic(cron="* * * * *", periodic_id="manager")
# The queueing lock keeps at most one manager job waiting: ticks missed while it was busy
# are skipped, not piled up.
@app.task(name="manager", queue=MANAGER_QUEUE, pass_context=True, queueing_lock="manager")
async def manager(context: JobContext, timestamp: int) -> None:
    def reap() -> list[int]:
        with session_scope() as session:
            delete_old_counters(session)  # API and login rate-limit windows
            return reap_stalled_runs(session)

    reaped = await asyncio.to_thread(reap)
    stalled_jobs = await fail_stalled_jobs(context.app)
    queued = await enqueue_due(context.app)
    if queued or reaped or stalled_jobs:
        log.info(
            "manager: queued %d sources, failed %d stalled runs and %d stalled jobs",
            len(queued),
            len(reaped),
            len(stalled_jobs),
        )


async def run_workers(concurrency: int, browser_concurrency: int = 1) -> None:
    """The manager's worker (one slot), the source runs' worker and the browser runs'
    worker (rung 5, a few slots: each run holds a Chromium), in one process.

    With one shared worker, a few long first runs (big boards, a details call per job) held
    every slot and the manager's jobs waited behind them: nothing was scheduled and stalled
    jobs weren't failed until a slot freed (seen 2026-11-22, an hour without scheduling).
    """
    async with app.open_async():
        await asyncio.gather(
            app.run_worker_async(
                queues=[MANAGER_QUEUE], concurrency=1, name="manager",
                install_signal_handlers=False,
            ),
            app.run_worker_async(queues=[SOURCES_QUEUE], concurrency=concurrency, name="sources"),
            app.run_worker_async(
                queues=[BROWSER_QUEUE], concurrency=browser_concurrency, name="browser",
                install_signal_handlers=False,
            ),
        )  # fmt: skip
