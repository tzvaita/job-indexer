"""fetch failures, alerts, host rate limits, closure counts

Revision ID: c3e8b51d07a4
Revises: 2a1fc10fa2c2
Create Date: 2026-11-21 14:30:00

Written by hand: autogenerate refuses while procrastinate's branch is unapplied.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c3e8b51d07a4"
down_revision: str | None = "2a1fc10fa2c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ALERT_TYPES = ("zero_results", "listing_drop", "coverage_drop", "repeated_failures", "stalled_run")


def upgrade() -> None:
    op.add_column(
        "runs", sa.Column("reopened_count", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(
        "runs", sa.Column("closures_held", sa.Boolean(), server_default="false", nullable=False)
    )

    op.create_table(
        "fetch_failures",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "run_id", sa.BigInteger(), sa.ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("sources.id"), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
    )
    op.create_index("ix_fetch_failures_run", "fetch_failures", ["run_id"])
    op.create_index("ix_fetch_failures_at", "fetch_failures", ["at"])

    op.create_table(
        "alerts",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), server_default="open", nullable=False),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("sources.id"), nullable=True),
        sa.Column("platform_id", sa.Integer(), sa.ForeignKey("platforms.id"), nullable=True),
        sa.Column(
            "run_id", sa.BigInteger(), sa.ForeignKey("runs.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column(
            "details", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("count", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "type IN (" + ", ".join(f"'{t}'" for t in ALERT_TYPES) + ")", name="type"
        ),
        sa.CheckConstraint("status IN ('open', 'acknowledged', 'resolved')", name="status"),
    )
    op.create_index("ix_alerts_status", "alerts", ["status", "created_at"])
    op.create_index(
        "ux_alerts_unresolved",
        "alerts",
        ["type", "source_id"],
        unique=True,
        postgresql_where=sa.text("status <> 'resolved'"),
        postgresql_nulls_not_distinct=True,
    )

    op.create_table(
        "host_rate_limits",
        sa.Column("host", sa.String(255), primary_key=True),
        sa.Column("next_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("host_rate_limits")
    op.drop_index("ux_alerts_unresolved", table_name="alerts")
    op.drop_index("ix_alerts_status", table_name="alerts")
    op.drop_table("alerts")
    op.drop_index("ix_fetch_failures_at", table_name="fetch_failures")
    op.drop_index("ix_fetch_failures_run", table_name="fetch_failures")
    op.drop_table("fetch_failures")
    op.drop_column("runs", "closures_held")
    op.drop_column("runs", "reopened_count")
