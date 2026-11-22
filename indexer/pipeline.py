"""Run loop: list a source, fetch details where needed, normalise, diff, save.

A run has two phases so no transaction stays open during network I/O:

1. collect: read what we already hold for the source, list the platform, fetch
   detail only for new or changed listings, normalise and validate.
2. apply: in one transaction, insert new postings, update changed ones with a
   posting_changes row per field, move timestamps, apply closure rules (ok, complete
   runs only; see closures.py), store fetch failures, schedule the next run and raise
   alerts. A failed run changes nothing but the source's failure count and schedule.
"""

from __future__ import annotations

import json
import zlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from indexer.alerts import FAILURES_BEFORE_ALERT, raise_alert, resolve_alerts
from indexer.closures import apply_closures
from indexer.connectors import get_connector
from indexer.connectors.base import Connector, IncompleteRun, RawJob, SourceNotFound, SourceRef
from indexer.db import session_scope
from indexer.diff import (
    changed_fields,
    comparable,
    content_hash,
    listing_hash,
    record_columns,
)
from indexer.jobs import sync_jobs
from indexer.models import FetchFailure as FetchFailureRow
from indexer.models import Posting, PostingChange, Run, Source
from indexer.normalise import looks_like_placeholder
from indexer.records import OPTIONAL_FIELDS, REQUIRED_FIELDS, JobRecord
from indexer.sources import source_ref
from indexer.transport import Blocked, FetchContext, FetchError, FetchFailure

RunStatus = Literal["ok", "partial", "failed"]

# After a failed run, retry after 15 minutes, doubling per failure in a row, up to a day.
FAILURE_BACKOFF_S = 15 * 60
MAX_BACKOFF_S = 24 * 3600
# Coverage alert: an optional field losing this many points against the previous run,
# when both runs saw at least COVERAGE_MIN_POSTINGS postings (fewer is too noisy).
COVERAGE_DROP = 0.20
COVERAGE_MIN_POSTINGS = 10


@dataclass
class InvalidJob:
    external_id: str
    errors: list[str]


@dataclass
class Item:
    raw: RawJob
    record: JobRecord
    listing_hash: str


@dataclass
class Existing:
    """What we hold for one posting, loaded before the run (no large text columns)."""

    id: int
    status: str
    content_hash: str
    listing_hash: str | None
    raw_payload: bytes | None

    def stored_detail(self) -> dict[str, Any] | None:
        if not self.raw_payload:
            return None
        return json.loads(zlib.decompress(self.raw_payload)).get("detail")


@dataclass
class RunResult:
    source: SourceRef
    status: RunStatus = "ok"
    complete: bool = True
    listed: int = 0
    items: list[Item] = field(default_factory=list)
    invalid: list[InvalidJob] = field(default_factory=list)
    present_ids: set[str] = field(default_factory=set)
    detail_requests: int = 0
    detail_failures: int = 0
    gone: int = 0  # listed, but their own page says they are over (counted as missing)
    error_class: str | None = None
    error: str | None = None
    requests: int = 0
    bytes: int = 0
    transport_rung: int = 1
    failures: list[FetchFailure] = field(default_factory=list)
    # Filled by apply().
    run_id: int | None = None
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    missing: int = 0
    closed: int = 0
    reopened: int = 0
    closures_held: str | None = None  # alert type that held this run's closures

    @property
    def records(self) -> list[JobRecord]:
        return [item.record for item in self.items]

    def coverage(self) -> dict[str, float]:
        """Share of valid records with each field filled."""
        records = self.records
        if not records:
            return {}
        return {
            name: sum(r.filled(name) for r in records) / len(records)
            for name in (*REQUIRED_FIELDS, *OPTIONAL_FIELDS)
        }


# --- phase 1: collect ----------------------------------------------------------


async def collect(
    connector: Connector,
    source: SourceRef,
    ctx: FetchContext,
    *,
    existing: dict[str, Existing] | None = None,
    details: bool = True,
    limit: int | None = None,
) -> RunResult:
    """List, fetch detail where needed, normalise and validate. Touches no database.

    Detail is fetched only for postings that are new or whose listing payload changed.
    Otherwise (and whenever a fresh fetch is skipped or fails) the stored detail is reused,
    so an unchanged posting never looks changed just because detail wasn't re-read.
    """
    existing = existing or {}
    result = RunResult(source=source, transport_rung=connector.transport.rung)
    raws: list[RawJob] = []
    try:
        async for raw in connector.list_jobs(source, ctx):
            if raw.external_id in result.present_ids:
                continue  # duplicate in the listing; keep the first copy
            result.listed += 1
            result.present_ids.add(raw.external_id)
            if limit is not None and len(raws) >= limit:
                result.complete = False
                continue
            raws.append(raw)
    except (SourceNotFound, IncompleteRun, FetchError) as exc:
        result.status, result.complete = "failed", False
        result.error_class, result.error = _error_class(exc), str(exc)
        result.present_ids.clear()
        _count_transport(result, ctx)
        return result

    for raw in raws:
        lhash = listing_hash(raw.data)
        prev = existing.get(raw.external_id)
        if connector.has_detail:
            stored = prev.stored_detail() if prev else None
            listing_same = prev is not None and prev.listing_hash == lhash
            if details and not (listing_same and stored is not None):
                result.detail_requests += 1
                try:
                    raw = await connector.fetch_detail(raw, ctx)
                except FetchError:
                    result.detail_failures += 1
                    raw.detail = stored
            else:
                raw.detail = stored
        if connector.is_gone(raw):
            result.present_ids.discard(raw.external_id)
            result.gone += 1
            continue
        try:
            record = connector.normalise(raw)
        except ValidationError as exc:
            errors = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
            result.invalid.append(InvalidJob(raw.external_id, errors))
            continue
        if looks_like_placeholder(record.description_text):
            result.invalid.append(InvalidJob(raw.external_id, ["description: placeholder text"]))
            continue
        result.items.append(Item(raw=raw, record=record, listing_hash=lhash))

    # Partial means something could not be fetched (CLAUDE.md section 8). A posting that
    # fails validation was still listed, so it counts as present and cannot cause a wrong
    # closure; it is counted on the run (invalid_count) instead.
    if result.detail_failures:
        result.status = "partial"
    _count_transport(result, ctx)
    return result


async def dry_run(
    connector: Connector,
    source: SourceRef,
    ctx: FetchContext,
    *,
    details: bool = True,
    limit: int | None = None,
) -> RunResult:
    """Read one source without the database. With `limit`, the run is incomplete."""
    return await collect(connector, source, ctx, details=details, limit=limit)


def _count_transport(result: RunResult, ctx: FetchContext) -> None:
    result.requests, result.bytes = ctx.requests, ctx.bytes
    result.failures = list(ctx.failures)


# --- full run --------------------------------------------------------------------


async def run_source(source_id: int, ctx: FetchContext, *, details: bool = True) -> RunResult:
    """Refresh one source and record the run. Raises only on bugs, never on fetch errors."""
    with session_scope() as session:
        source = session.get(Source, source_id)
        if source is None:
            raise LookupError(f"no source with id {source_id}")
        ref = source_ref(source)
    try:
        connector = get_connector(ref.platform)
    except KeyError as exc:
        record_failed_run(source_id, "NoConnector", str(exc))
        raise
    with session_scope() as session:
        run = Run(source_id=source_id, status="running", transport_rung=connector.transport.rung)
        session.add(run)
        session.flush()
        run_id = run.id
        existing = load_existing(session, source_id)

    try:
        result = await collect(connector, ref, ctx, existing=existing, details=details)
        result.run_id = run_id
        with session_scope() as session:
            apply(session, source_id, run_id, result, existing)
    except Exception as exc:
        # A bug, not a fetch error. Record the run as failed and back off, then re-raise.
        with session_scope() as session:
            now = datetime.now(UTC)
            run = session.get(Run, run_id)
            run.status, run.complete = "failed", False
            run.error_class, run.error_message = type(exc).__name__, str(exc)[:2000]
            run.finished_at = now
            run.requests, run.bytes = ctx.requests, ctx.bytes
            _save_fetch_failures(session, run_id, source_id, list(ctx.failures))
            record_failure(session, session.get(Source, source_id), run_id, now, run.error_class)
        raise
    return result


def load_existing(session: Session, source_id: int) -> dict[str, Existing]:
    rows = session.execute(
        select(
            Posting.external_id,
            Posting.id,
            Posting.status,
            Posting.content_hash,
            Posting.listing_hash,
            Posting.raw_payload,
        ).where(Posting.source_id == source_id)
    )
    return {
        r.external_id: Existing(r.id, r.status, r.content_hash, r.listing_hash, r.raw_payload)
        for r in rows
    }


# --- phase 2: apply --------------------------------------------------------------


def apply(
    session: Session,
    source_id: int,
    run_id: int,
    result: RunResult,
    existing: dict[str, Existing],
) -> None:
    now = datetime.now(UTC)
    run = session.get(Run, run_id)
    source = session.get(Source, source_id)
    run.finished_at = now
    run.status, run.complete = result.status, result.complete
    run.error_class, run.error_message = result.error_class, result.error
    run.requests, run.bytes = result.requests, result.bytes
    run.transport_rung = result.transport_rung
    _save_fetch_failures(session, run_id, source_id, result.failures)

    if result.status == "failed":
        record_failure(session, source, run_id, now, result.error_class)
        return  # a failed run changes no posting
    source.consecutive_failures = 0
    source.next_run_at = now + timedelta(seconds=source.refresh_interval_s)
    resolve_alerts(session, "repeated_failures", source_id, note=f"run {run_id} succeeded")

    seen_ids: list[int] = []
    added: list[Posting] = []
    touched: list[int] = []  # changed or reopened; their jobs need refreshing
    for item in result.items:
        prev = existing.get(item.raw.external_id)
        columns = record_columns(item.record)
        chash = content_hash(columns)
        if prev is None:
            posting = Posting(
                source_id=source_id,
                external_id=item.raw.external_id,
                status="open",
                first_seen_at=now,
                last_seen_at=now,
                last_checked_at=now,
                content_hash=chash,
                listing_hash=item.listing_hash,
                raw_payload=_pack(item.raw),
                **columns,
            )
            session.add(posting)
            added.append(posting)
            result.new += 1
            continue

        seen_ids.append(prev.id)
        if chash == prev.content_hash and prev.status == "open":
            result.unchanged += 1
            # Save the payload when the raw listing moved without changing the record, or
            # when a detail arrived for a posting stored without one (it is reused next run).
            gained_detail = item.raw.detail is not None and prev.stored_detail() is None
            if prev.listing_hash != item.listing_hash or gained_detail:
                session.execute(
                    update(Posting)
                    .where(Posting.id == prev.id)
                    .values(listing_hash=item.listing_hash, raw_payload=_pack(item.raw))
                )
            continue

        posting = session.get(Posting, prev.id)
        old = {name: getattr(posting, name) for name in columns}
        for name in changed_fields(old, columns):
            session.add(
                PostingChange(
                    posting_id=posting.id,
                    run_id=run_id,
                    changed_at=now,
                    field=name,
                    old_value=comparable(old[name]),
                    new_value=comparable(columns[name]),
                )
            )
        if posting.status != "open":  # reappeared after closing: reopen and log it
            result.reopened += 1
            session.add(
                PostingChange(
                    posting_id=posting.id,
                    run_id=run_id,
                    changed_at=now,
                    field="status",
                    old_value=posting.status,
                    new_value="open",
                )
            )
            posting.status, posting.closed_at = "open", None
        for name, value in columns.items():
            setattr(posting, name, value)
        posting.content_hash = chash
        posting.listing_hash = item.listing_hash
        posting.raw_payload = _pack(item.raw)
        touched.append(posting.id)
        result.changed += 1

    session.flush()
    sync_jobs(session, [p.id for p in added] + touched)

    # Postings that were listed but failed validation are still present on the platform.
    seen_ids += [existing[i].id for i in (b.external_id for b in result.invalid) if i in existing]
    if seen_ids:
        session.execute(
            update(Posting)
            .where(Posting.id.in_(seen_ids))
            .values(last_seen_at=now, last_checked_at=now, missed_runs=0)
        )

    missing = [
        e.id for ext, e in existing.items() if e.status == "open" and ext not in result.present_ids
    ]
    if result.complete:
        result.missing = len(missing)
    if result.status == "ok" and result.complete:
        # Only an ok, complete run may count misses and close postings.
        outcome = apply_closures(
            session,
            source_id=source_id,
            run_id=run_id,
            open_before=sum(e.status == "open" for e in existing.values()),
            listed=len(result.present_ids),
            missing_ids=missing,
            now=now,
        )
        result.closed, result.closures_held = outcome.closed, outcome.held

    run.seen_count = len(result.present_ids)
    run.new_count, run.changed_count = result.new, result.changed
    run.missing_count = result.missing
    run.closed_count, run.reopened_count = result.closed, result.reopened
    run.closures_held = result.closures_held is not None
    run.invalid_count = len(result.invalid)
    run.field_coverage = result.coverage()
    _check_coverage(session, source_id, run_id, result)


def _error_class(exc: BaseException) -> str:
    """The exception's name, or "Blocked" when a challenge page lies behind it (connectors
    wrap fetch errors in IncompleteRun), so blocked sources stand out on the dashboard."""
    seen = exc
    while seen is not None:
        if isinstance(seen, Blocked):
            return "Blocked"
        seen = seen.__cause__
    return type(exc).__name__


def record_failed_run(source_id: int, error_class: str, message: str) -> int:
    """A run that could not start (e.g. no connector for the platform in this build).

    Recorded like any failed run, so it shows on the dashboard, backs off and alerts,
    instead of vanishing with the queue job. Returns the run id.
    """
    now = datetime.now(UTC)
    with session_scope() as session:
        run = Run(
            source_id=source_id,
            status="failed",
            complete=False,
            started_at=now,
            finished_at=now,
            error_class=error_class,
            error_message=message[:2000],
        )
        session.add(run)
        session.flush()
        record_failure(session, session.get(Source, source_id), run.id, now, error_class)
        return run.id


def record_failure(
    session: Session, source: Source, run_id: int, now: datetime, error_class: str | None
) -> None:
    """Count a failed run, back off the next attempt, alert after several in a row."""
    source.consecutive_failures += 1
    n = source.consecutive_failures
    delay = min(FAILURE_BACKOFF_S * 2 ** (n - 1), MAX_BACKOFF_S)
    source.next_run_at = now + timedelta(seconds=delay)
    if n >= FAILURES_BEFORE_ALERT:
        raise_alert(
            session,
            "repeated_failures",
            source_id=source.id,
            run_id=run_id,
            details={"consecutive_failures": n, "last_error": error_class},
        )


def _save_fetch_failures(
    session: Session, run_id: int, source_id: int, failures: list[FetchFailure]
) -> None:
    session.add_all(
        FetchFailureRow(
            run_id=run_id,
            source_id=source_id,
            at=f.at,
            url=f.url,
            http_status=f.status,
            error=f.error[:2000],
            attempt=f.attempt,
        )
        for f in failures
    )


def _check_coverage(session: Session, source_id: int, run_id: int, result: RunResult) -> None:
    """Alert when a field's coverage falls against the source's previous successful run."""
    current = result.coverage()
    if not current:
        return
    previous = session.execute(
        select(Run.field_coverage, Run.seen_count)
        .where(
            Run.source_id == source_id,
            Run.id < run_id,
            Run.status.in_(("ok", "partial")),
            Run.field_coverage.isnot(None),
        )
        .order_by(Run.id.desc())
        .limit(1)
    ).first()
    if previous is None or not previous.field_coverage:
        return
    enough = (
        len(result.items) >= COVERAGE_MIN_POSTINGS and previous.seen_count >= COVERAGE_MIN_POSTINGS
    )
    drops = {}
    for name, now_share in current.items():
        before = previous.field_coverage.get(name)
        if before is None:
            continue
        if name in REQUIRED_FIELDS:
            dropped = now_share < 1 <= before
        else:
            dropped = enough and before - now_share > COVERAGE_DROP
        if dropped:
            drops[name] = {"previous": round(before, 4), "current": round(now_share, 4)}
    if drops:
        raise_alert(
            session, "coverage_drop", source_id=source_id, run_id=run_id, details={"fields": drops}
        )


def _pack(raw: RawJob) -> bytes:
    """Latest raw payload, compressed, so normaliser fixes can be replayed without fetching."""
    blob = json.dumps({"data": raw.data, "detail": raw.detail}, separators=(",", ":"))
    return zlib.compress(blob.encode(), level=6)
