"""Add moderation metadata, file metadata, and soft-delete columns to resources.

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "resources",
        sa.Column("file_original_name", sa.String(255), nullable=True),
    )
    op.add_column(
        "resources",
        sa.Column("file_size_bytes", sa.Integer(), nullable=True),
    )
    op.add_column(
        "resources",
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "resources",
        sa.Column("moderated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "resources",
        sa.Column(
            "moderated_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "resources",
        sa.Column("rejection_reason", sa.Text(), nullable=True),
    )
    op.add_column(
        "resources",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_resources_moderated_by_user_id",
        "resources",
        ["moderated_by_user_id"],
        unique=False,
    )
    op.create_index("ix_resources_deleted_at", "resources", ["deleted_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_resources_deleted_at", table_name="resources")
    op.drop_index("ix_resources_moderated_by_user_id", table_name="resources")
    op.drop_column("resources", "deleted_at")
    op.drop_column("resources", "rejection_reason")
    op.drop_column("resources", "moderated_by_user_id")
    op.drop_column("resources", "moderated_at")
    op.drop_column("resources", "submitted_at")
    op.drop_column("resources", "file_size_bytes")
    op.drop_column("resources", "file_original_name")
