"""Add student_note column to withdrawal_requests.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "withdrawal_requests",
        sa.Column("student_note", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("withdrawal_requests", "student_note")
