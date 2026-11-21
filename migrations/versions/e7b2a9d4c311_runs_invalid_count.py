"""runs.invalid_count

Revision ID: e7b2a9d4c311
Revises: d41a6c2f9e10
Create Date: 2026-11-21 17:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e7b2a9d4c311"
down_revision: str | None = "d41a6c2f9e10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "runs", sa.Column("invalid_count", sa.Integer(), server_default="0", nullable=False)
    )


def downgrade() -> None:
    op.drop_column("runs", "invalid_count")
