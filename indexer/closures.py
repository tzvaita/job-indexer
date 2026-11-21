"""Closure rules and safety checks (CLAUDE.md section 8).

Only an `ok`, complete run reaches this code. Partial and failed runs close nothing and
leave `missed_runs` alone.

1. Missing from one ok, complete run: `missed_runs = 1`, stays open.
2. Missing from a second in a row: closed, `closed_at` set, a status change logged.
5. A closed posting that reappears is reopened (handled in pipeline.apply).

Safety checks hold every closure of the run and raise an alert:
- the source had open postings and listed none (zero_results);
- more than 40% of its open postings are missing from this run (listing_drop).
`missed_runs` still counts up while closures are held; a person releases them.

Not built yet: rule 3 (closing early on a 404 detail page) and rule 4 (JSON-LD
validThrough), which belongs to the job board connectors in step 8.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from indexer.alerts import raise_alert, set_status
from indexer.jobs import sync_jobs
from indexer.models import Alert, Posting, PostingChange, Run

CLOSE_AFTER_MISSED_RUNS = 2
# Hold closures when more than this share of open postings goes missing in one run.
DROP_HOLD_SHARE = 0.40


@dataclass
class ClosureOutcome:
    closed: int = 0
    held: str | None = None  # alert type that held the closures


def apply_closures(
    session: Session,
    *,
    source_id: int,
    run_id: int,
    open_before: int,
    listed: int,
    missing_ids: list[int],
    now: datetime,
) -> ClosureOutcome:
    """Count a miss for each missing posting, then close the ones missed twice in a row."""
    outcome = ClosureOutcome()
    if not missing_ids:
        return outcome
    rows = session.execute(
        update(Posting)
        .where(Posting.id.in_(missing_ids))
        .values(missed_runs=Posting.missed_runs + 1, last_checked_at=now)
        .returning(Posting.id, Posting.missed_runs)
    ).all()
    due = sorted(pid for pid, missed in rows if missed >= CLOSE_AFTER_MISSED_RUNS)

    if open_before and listed == 0:
        outcome.held = "zero_results"
    elif open_before and len(missing_ids) / open_before > DROP_HOLD_SHARE:
        outcome.held = "listing_drop"
    if outcome.held:
        raise_alert(
            session,
            outcome.held,
            source_id=source_id,
            run_id=run_id,
            details={
                "open_before": open_before,
                "listed": listed,
                "missing": len(missing_ids),
                "would_close": len(due),
            },
        )
        return outcome

    outcome.closed = close_postings(session, due, run_id=run_id, now=now)
    return outcome


def close_postings(session: Session, posting_ids: list[int], *, run_id: int, now: datetime) -> int:
    """Mark open postings closed and log a status change for each. Returns how many."""
    if not posting_ids:
        return 0
    closed = session.scalars(
        update(Posting)
        .where(Posting.id.in_(posting_ids), Posting.status == "open")
        .values(status="closed", closed_at=now)
        .returning(Posting.id)
    ).all()
    session.add_all(
        PostingChange(
            posting_id=pid,
            run_id=run_id,
            changed_at=now,
            field="status",
            old_value="open",
            new_value="closed",
        )
        for pid in closed
    )
    sync_jobs(session, closed, rematch=False)  # a job closes when its last posting does
    return len(closed)


def release_held_closures(session: Session, alert_id: int, note: str | None = None) -> int:
    """A person accepted a held drop: close what the held run found missing.

    Closes the source's open postings that were absent from its latest ok, complete
    run, and resolves the alert. Refuses if that run is not the one the alert is about,
    because a newer run may have changed the picture.
    """
    alert = session.get(Alert, alert_id)
    if alert is None:
        raise LookupError(f"no alert {alert_id}")
    if alert.type not in ("zero_results", "listing_drop"):
        raise ValueError(f"alert {alert_id} is {alert.type}; only held closures can be released")
    if alert.status == "resolved":
        raise ValueError(f"alert {alert_id} is already resolved")
    latest = session.scalar(
        select(Run.id)
        .where(Run.source_id == alert.source_id, Run.status == "ok", Run.complete)
        .order_by(Run.id.desc())
        .limit(1)
    )
    if latest != alert.run_id:
        raise ValueError(
            f"alert {alert_id} is about run {alert.run_id}, but the latest complete run is "
            f"{latest}; look at that run first"
        )
    missing = session.scalars(
        select(Posting.id).where(
            Posting.source_id == alert.source_id,
            Posting.status == "open",
            Posting.missed_runs >= 1,
        )
    ).all()
    closed = close_postings(session, list(missing), run_id=alert.run_id, now=datetime.now(UTC))
    run = session.get(Run, alert.run_id)
    run.closed_count += closed
    set_status(session, alert_id, "resolved", note or f"released: closed {closed} postings")
    return closed
