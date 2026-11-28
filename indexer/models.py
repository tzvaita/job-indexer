"""SQLAlchemy tables. So far: platforms, sources, runs, postings, posting_changes,
fetch_failures, alerts, host_rate_limits, companies, jobs, api_keys and rate_counters.
The rest of the data model in CLAUDE.md section 5 is added in the steps that use it.
Procrastinate's tables come from its own Alembic branch."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB}


def _now() -> Any:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Platform(Base):
    __tablename__ = "platforms"
    __table_args__ = (
        CheckConstraint("kind IN ('ats', 'board')", name="kind"),
        CheckConstraint(
            "build_status IN ('planned', 'building', 'live', 'blocked')", name="build_status"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(8))
    family: Mapped[str] = mapped_column(String(32))
    provides: Mapped[dict[str, Any]] = mapped_column(server_default="{}")
    transport: Mapped[dict[str, Any]] = mapped_column(server_default="{}")
    build_status: Mapped[str] = mapped_column(String(16), server_default="planned")
    created_at: Mapped[datetime] = _now()

    sources: Mapped[list[Source]] = relationship(back_populates="platform")


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (
        UniqueConstraint("platform_id", "identifier"),
        Index("ix_sources_next_run_at", "next_run_at", postgresql_where="active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    platform_id: Mapped[int] = mapped_column(ForeignKey("platforms.id"))
    identifier: Mapped[str] = mapped_column(String(255))
    url: Mapped[str | None] = mapped_column(Text)
    company_name: Mapped[str | None] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    refresh_interval_s: Mapped[int] = mapped_column(Integer, server_default=str(12 * 3600))
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consecutive_failures: Mapped[int] = mapped_column(Integer, server_default="0")
    transport_override: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _now()

    platform: Mapped[Platform] = relationship(back_populates="sources")


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'ok', 'partial', 'failed')", name="status"),
        Index("ix_runs_source_started", "source_id", "started_at"),
        Index("ix_runs_started_at", "started_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    started_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), server_default="running")
    complete: Mapped[bool] = mapped_column(Boolean, server_default="false")
    seen_count: Mapped[int] = mapped_column(Integer, server_default="0")
    new_count: Mapped[int] = mapped_column(Integer, server_default="0")
    changed_count: Mapped[int] = mapped_column(Integer, server_default="0")
    # Open postings absent from this run. Closure rules (step 3) act on them.
    missing_count: Mapped[int] = mapped_column(Integer, server_default="0")
    closed_count: Mapped[int] = mapped_column(Integer, server_default="0")
    reopened_count: Mapped[int] = mapped_column(Integer, server_default="0")
    # Listed postings that failed validation (not saved; still count as present).
    invalid_count: Mapped[int] = mapped_column(Integer, server_default="0")
    # A safety check (zero results, big drop) stopped this run from closing anything.
    closures_held: Mapped[bool] = mapped_column(Boolean, server_default="false")
    field_coverage: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_class: Mapped[str | None] = mapped_column(String(128))
    error_message: Mapped[str | None] = mapped_column(Text)
    transport_rung: Mapped[int] = mapped_column(Integer, server_default="1")
    requests: Mapped[int] = mapped_column(Integer, server_default="0")
    bytes: Mapped[int] = mapped_column(BigInteger, server_default="0")


class Posting(Base):
    __tablename__ = "postings"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id"),
        CheckConstraint("status IN ('open', 'closed')", name="status"),
        Index("ix_postings_source_status", "source_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    external_id: Mapped[str] = mapped_column(String(255))
    source_url: Mapped[str] = mapped_column(Text)
    apply_url: Mapped[str] = mapped_column(Text)

    title: Mapped[str] = mapped_column(Text)
    company: Mapped[str] = mapped_column(Text)
    description_html: Mapped[str] = mapped_column(Text)
    description_text: Mapped[str] = mapped_column(Text)
    location: Mapped[str] = mapped_column(Text)
    locations: Mapped[list[Any]] = mapped_column(server_default="[]")
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    salary_period: Mapped[str | None] = mapped_column(String(8))
    salary_raw: Mapped[str | None] = mapped_column(Text)
    employment_type: Mapped[str | None] = mapped_column(String(16))
    remote: Mapped[str | None] = mapped_column(String(8))  # remote | hybrid | onsite
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    requisition_id: Mapped[str | None] = mapped_column(String(255))

    first_seen_at: Mapped[datetime] = _now()
    last_seen_at: Mapped[datetime] = _now()
    last_checked_at: Mapped[datetime] = _now()
    status: Mapped[str] = mapped_column(String(8), server_default="open")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    missed_runs: Mapped[int] = mapped_column(Integer, server_default="0")
    content_hash: Mapped[str] = mapped_column(String(64))  # over normalised fields
    listing_hash: Mapped[str | None] = mapped_column(String(64))  # over the raw listing item
    raw_payload: Mapped[bytes | None] = mapped_column(LargeBinary)  # zlib-compressed JSON
    # The canonical opening this posting belongs to (jobs.py). One job per posting until
    # deduplication (step 6) merges them.
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"), index=True)


class PostingChange(Base):
    """One field of one posting changing in one run."""

    __tablename__ = "posting_changes"
    __table_args__ = (
        Index("ix_posting_changes_posting", "posting_id", "changed_at"),
        Index("ix_posting_changes_changed_at", "changed_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    posting_id: Mapped[int] = mapped_column(ForeignKey("postings.id", ondelete="CASCADE"))
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    changed_at: Mapped[datetime] = _now()
    field: Mapped[str] = mapped_column(String(32))
    old_value: Mapped[Any | None] = mapped_column(JSONB)
    new_value: Mapped[Any | None] = mapped_column(JSONB)


class FetchFailure(Base):
    """One failed request (one attempt) in one run."""

    __tablename__ = "fetch_failures"
    __table_args__ = (
        Index("ix_fetch_failures_run", "run_id"),
        Index("ix_fetch_failures_at", "at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    url: Mapped[str] = mapped_column(Text)
    http_status: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str] = mapped_column(Text)
    attempt: Mapped[int] = mapped_column(Integer)


ALERT_TYPES = (
    "zero_results",  # a source that had jobs listed none
    "listing_drop",  # open postings fell by more than the hold threshold in one run
    "coverage_drop",  # a field's coverage fell against the previous run
    "repeated_failures",  # several failed runs in a row
    "stalled_run",  # a run stayed `running` far too long (worker died)
)
ALERT_STATUSES = ("open", "acknowledged", "resolved")


class Alert(Base):
    """One problem for a person to look at."""

    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint("type IN (" + ", ".join(f"'{t}'" for t in ALERT_TYPES) + ")", name="type"),
        CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in ALERT_STATUSES) + ")", name="status"
        ),
        Index("ix_alerts_status", "status", "created_at"),
        # At most one unresolved alert per type and source; repeats bump `count`.
        Index(
            "ux_alerts_unresolved",
            "type",
            "source_id",
            unique=True,
            postgresql_where="status <> 'resolved'",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), server_default="open")
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id"))
    platform_id: Mapped[int | None] = mapped_column(ForeignKey("platforms.id"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    details: Mapped[dict[str, Any]] = mapped_column(server_default="{}")
    count: Mapped[int] = mapped_column(Integer, server_default="1")
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)


class ApiKey(Base):
    """One key for the public /v1 API. Only a hash of the key is stored."""

    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    prefix: Mapped[str] = mapped_column(String(16))  # shown in listings to tell keys apart
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    per_minute: Mapped[int] = mapped_column(Integer, server_default="600")
    created_at: Mapped[datetime] = _now()
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RateCounter(Base):
    """Requests in one fixed time window for one bucket (an API key, a client IP, logins)."""

    __tablename__ = "rate_counters"

    bucket: Mapped[str] = mapped_column(String(200), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, server_default="1")


class HostRateLimit(Base):
    """Next free request slot per host, shared by every worker (CLAUDE.md section 8)."""

    __tablename__ = "host_rate_limits"

    host: Mapped[str] = mapped_column(String(255), primary_key=True)
    next_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Company(Base):
    """One employer. `key` is the normalised name (normalise/company.py)."""

    __tablename__ = "companies"
    __table_args__ = (
        Index(
            "ix_companies_key_trgm",
            "key",
            postgresql_using="gin",
            postgresql_ops={"key": "public.gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text)  # as first seen
    key: Mapped[str] = mapped_column(Text, unique=True)
    domain: Mapped[str | None] = mapped_column(String(255))  # careers domain; set in step 6
    created_at: Mapped[datetime] = _now()


class Job(Base):
    """One canonical opening: what search returns. Fields come from its primary posting
    (open first, then employer ATS over job board, then most recently seen)."""

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'closed')", name="status"),
        Index("ix_jobs_search", "search_vector", postgresql_using="gin"),
        Index("ix_jobs_status_sort", "status", "sort_at", "id"),
        Index(
            "ix_jobs_location_trgm",
            "location_search",
            postgresql_using="gin",
            postgresql_ops={"location_search": "public.gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    primary_posting_id: Mapped[int | None] = mapped_column(
        ForeignKey("postings.id", use_alter=True, name="fk_jobs_primary_posting")
    )
    title: Mapped[str] = mapped_column(Text, server_default="")
    location: Mapped[str] = mapped_column(Text, server_default="")
    locations: Mapped[list[Any]] = mapped_column(server_default="[]")
    location_search: Mapped[str] = mapped_column(Text, server_default="")  # lower-case, all
    remote: Mapped[str | None] = mapped_column(String(8))
    employment_type: Mapped[str | None] = mapped_column(String(16))
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    salary_period: Mapped[str | None] = mapped_column(String(8))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[datetime] = _now()
    # Newest first in browse order: posted date, else first seen.
    sort_at: Mapped[datetime] = _now()
    status: Mapped[str] = mapped_column(String(8), server_default="open")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    search_vector: Mapped[Any | None] = mapped_column(TSVECTOR)
    updated_at: Mapped[datetime] = _now()
