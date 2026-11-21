"""Run loop: list a source, fetch details where needed, normalise, diff, save.

A run has two phases so no transaction stays open during network I/O:

1. collect: read what we already hold for the source, list the platform, fetch
   detail only for new or changed listings, normalise and validate.
2. apply: in one transaction, insert new postings, update changed ones with a
   posting_changes row per field, move timestamps, and finish the run row.

Closure rules (CLAUDE.md section 8) arrive in step 3. Until then missing postings
are counted on the run and left open.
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
from indexer.models import Posting, PostingChange, Run, Source
from indexer.records import OPTIONAL_FIELDS, REQUIRED_FIELDS, JobRecord
from indexer.sources import source_ref
from indexer.transport import FetchContext, FetchError

RunStatus = Literal["ok", "partial", "failed"]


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
    error_class: str | None = None
    error: str | None = None
    requests: int = 0
    bytes: int = 0
    transport_rung: int = 1
    # Filled by apply().
    run_id: int | None = None
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    missing: int = 0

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
        result.error_class, result.error = type(exc).__name__, str(exc)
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
        try:
            record = connector.normalise(raw)
        except ValidationError as exc:
            errors = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
            result.invalid.append(InvalidJob(raw.external_id, errors))
            continue
        result.items.append(Item(raw=raw, record=record, listing_hash=lhash))

    if result.detail_failures or result.invalid:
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


# --- full run --------------------------------------------------------------------


async def run_source(source_id: int, ctx: FetchContext, *, details: bool = True) -> RunResult:
    """Refresh one source and record the run. Raises only on bugs, never on fetch errors."""
    with session_scope() as session:
        source = session.get(Source, source_id)
        if source is None:
            raise LookupError(f"no source with id {source_id}")
        ref = source_ref(source)
        connector = get_connector(ref.platform)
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
        with session_scope() as session:
            run = session.get(Run, run_id)
            run.status, run.complete = "failed", False
            run.error_class, run.error_message = type(exc).__name__, str(exc)[:2000]
            run.finished_at = datetime.now(UTC)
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
    source.next_run_at = now + timedelta(seconds=source.refresh_interval_s)

    if result.status == "failed":
        source.consecutive_failures += 1
        return  # a failed run changes nothing else
    source.consecutive_failures = 0

    seen_ids: list[int] = []
    for item in result.items:
        prev = existing.get(item.raw.external_id)
        columns = record_columns(item.record)
        chash = content_hash(columns)
        if prev is None:
            session.add(
                Posting(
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
            )
            result.new += 1
            continue

        seen_ids.append(prev.id)
        if chash == prev.content_hash and prev.status == "open":
            result.unchanged += 1
            if prev.listing_hash != item.listing_hash:  # raw moved, normalised didn't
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
        if posting.status != "open":  # reappeared after closing (closing arrives in step 3)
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
        result.changed += 1

    # Postings that were listed but failed validation are still present on the platform.
    seen_ids += [existing[i].id for i in (b.external_id for b in result.invalid) if i in existing]
    if seen_ids:
        session.execute(
            update(Posting)
            .where(Posting.id.in_(seen_ids))
            .values(last_seen_at=now, last_checked_at=now, missed_runs=0)
        )

    if result.complete:
        missing = [
            e.id
            for ext, e in existing.items()
            if e.status == "open" and ext not in result.present_ids
        ]
        result.missing = len(missing)
        if missing:
            # We looked and they were absent: checked, not seen. Closing is step 3.
            session.execute(
                update(Posting).where(Posting.id.in_(missing)).values(last_checked_at=now)
            )

    run.seen_count = len(result.present_ids)
    run.new_count, run.changed_count = result.new, result.changed
    run.missing_count = result.missing
    run.field_coverage = result.coverage()


def _pack(raw: RawJob) -> bytes:
    """Latest raw payload, compressed, so normaliser fixes can be replayed without fetching."""
    blob = json.dumps({"data": raw.data, "detail": raw.detail}, separators=(",", ":"))
    return zlib.compress(blob.encode(), level=6)
