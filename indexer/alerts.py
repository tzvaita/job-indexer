"""Alerts: problems for a person to look at (CLAUDE.md sections 8 and 10).

At most one unresolved alert exists per type and source. Raising the same alert again
bumps its `count` and refreshes its details instead of adding a row.

Who resolves what:
- repeated_failures resolves itself on the source's next successful run.
- zero_results and listing_drop hold closures; a person releases or resolves them
  (`indexer alerts release` closes what the held run would have closed).
- coverage_drop and stalled_run are resolved by a person.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from indexer.models import Alert, Source

# Failed runs in a row before a repeated_failures alert.
FAILURES_BEFORE_ALERT = 3


def raise_alert(
    session: Session,
    type_: str,
    *,
    source_id: int | None = None,
    run_id: int | None = None,
    details: dict[str, Any] | None = None,
) -> int:
    """Open an alert, or bump the unresolved one of the same type and source. Returns its id."""
    platform_id = None
    if source_id is not None:
        platform_id = session.scalar(select(Source.platform_id).where(Source.id == source_id))
    stmt = insert(Alert).values(
        type=type_,
        source_id=source_id,
        platform_id=platform_id,
        run_id=run_id,
        details=details or {},
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["type", "source_id"],
        # Literal SQL, not a bound parameter: once psycopg prepares the statement (after
        # 5 runs on a connection) Postgres switches to a generic plan after 5 more, and a
        # parameter there can't be matched to the partial index's predicate, so the
        # 11th upsert on a long-lived connection failed with "no unique or exclusion
        # constraint matching the ON CONFLICT specification".
        index_where=text("status <> 'resolved'"),
        set_={
            "count": Alert.count + 1,
            "run_id": stmt.excluded.run_id,
            "details": stmt.excluded.details,
            "updated_at": func.now(),
        },
    ).returning(Alert.id)
    return session.execute(stmt).scalar_one()


def resolve_alerts(session: Session, type_: str, source_id: int, note: str) -> int:
    """Resolve unresolved alerts of one type for one source. Returns how many."""
    result = session.execute(
        update(Alert)
        .where(Alert.type == type_, Alert.source_id == source_id, Alert.status != "resolved")
        .values(status="resolved", resolved_at=datetime.now(UTC), updated_at=func.now(), note=note)
    )
    return result.rowcount or 0


def set_status(session: Session, alert_id: int, status: str, note: str | None = None) -> Alert:
    alert = session.get(Alert, alert_id)
    if alert is None:
        raise LookupError(f"no alert {alert_id}")
    alert.status = status
    alert.updated_at = datetime.now(UTC)
    if note:
        alert.note = note
    if status == "resolved":
        alert.resolved_at = datetime.now(UTC)
    return alert


def open_count(session: Session) -> int:
    return (
        session.scalar(select(func.count()).select_from(Alert).where(Alert.status == "open")) or 0
    )
