"""companies, jobs and search indexes

Revision ID: d41a6c2f9e10
Revises: c3e8b51d07a4
Create Date: 2026-11-21 16:00:00

Jobs for existing postings are created by `indexer reindex-jobs`, not here.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d41a6c2f9e10"
down_revision: str | None = "c3e8b51d07a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Trusted extension since Postgres 13: the database owner may create it.
    # Always in `public`, and opclasses named with the schema, so tables in other schemas
    # (the test suite uses one per test) find it too.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public")

    op.create_table(
        "companies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False, unique=True),
        sa.Column("domain", sa.String(255), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_companies_key_trgm",
        "companies",
        ["key"],
        postgresql_using="gin",
        postgresql_ops={"key": "public.gin_trgm_ops"},
    )

    now = sa.func.now()
    op.create_table(
        "jobs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("primary_posting_id", sa.BigInteger(), nullable=True),
        sa.Column("title", sa.Text(), server_default="", nullable=False),
        sa.Column("location", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "locations", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
        sa.Column("location_search", sa.Text(), server_default="", nullable=False),
        sa.Column("remote", sa.String(8), nullable=True),
        sa.Column("employment_type", sa.String(16), nullable=True),
        sa.Column("salary_min", sa.Numeric(14, 2), nullable=True),
        sa.Column("salary_max", sa.Numeric(14, 2), nullable=True),
        sa.Column("salary_currency", sa.String(3), nullable=True),
        sa.Column("salary_period", sa.String(8), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("sort_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("status", sa.String(8), server_default="open", nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("search_vector", postgresql.TSVECTOR(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.CheckConstraint("status IN ('open', 'closed')", name="status"),
    )
    op.create_index("ix_jobs_company_id", "jobs", ["company_id"])
    op.create_index("ix_jobs_search", "jobs", ["search_vector"], postgresql_using="gin")
    op.create_index("ix_jobs_status_sort", "jobs", ["status", "sort_at", "id"])
    op.create_index(
        "ix_jobs_location_trgm",
        "jobs",
        ["location_search"],
        postgresql_using="gin",
        postgresql_ops={"location_search": "public.gin_trgm_ops"},
    )

    op.add_column("postings", sa.Column("job_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key("fk_postings_job", "postings", "jobs", ["job_id"], ["id"])
    op.create_index("ix_postings_job_id", "postings", ["job_id"])
    op.create_foreign_key(
        "fk_jobs_primary_posting", "jobs", "postings", ["primary_posting_id"], ["id"]
    )


def downgrade() -> None:
    op.drop_constraint("fk_jobs_primary_posting", "jobs", type_="foreignkey")
    op.drop_index("ix_postings_job_id", table_name="postings")
    op.drop_constraint("fk_postings_job", "postings", type_="foreignkey")
    op.drop_column("postings", "job_id")
    op.drop_table("jobs")
    op.drop_index("ix_companies_key_trgm", table_name="companies")
    op.drop_table("companies")
    # pg_trgm is left installed; other schemas in the database may use it.
