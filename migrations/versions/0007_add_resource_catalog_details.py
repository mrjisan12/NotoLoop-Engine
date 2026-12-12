"""Add resource catalog metadata columns and resource_purchases table.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "resources",
        sa.Column(
            "study_level_id",
            sa.BigInteger(),
            sa.ForeignKey("study_levels.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "resources",
        sa.Column("format", sa.String(20), nullable=False, server_default="PDF"),
    )
    op.add_column(
        "resources",
        sa.Column("language", sa.String(40), nullable=False, server_default="English"),
    )
    op.add_column(
        "resources",
        sa.Column("semester", sa.String(60), nullable=True),
    )
    op.add_column(
        "resources",
        sa.Column("whats_included", sa.Text(), nullable=True),
    )
    op.add_column(
        "resources",
        sa.Column("preview_pages", sa.Text(), nullable=True),
    )
    op.add_column(
        "resources",
        sa.Column("is_trending", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "resources",
        sa.Column("is_featured", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    op.create_index("ix_resources_study_level_id", "resources", ["study_level_id"], unique=False)
    op.create_index("ix_resources_is_trending", "resources", ["is_trending"], unique=False)
    op.create_index("ix_resources_is_featured", "resources", ["is_featured"], unique=False)

    op.create_table(
        "resource_purchases",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "buyer_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "resource_id",
            sa.BigInteger(),
            sa.ForeignKey("resources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("amount_paid", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("payment_method", sa.String(30), nullable=False, server_default="bKash"),
        sa.Column("transaction_ref", sa.String(120), nullable=True),
        sa.Column("status", sa.String(30), nullable=False, server_default="completed"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("buyer_user_id", "resource_id", name="uq_resource_purchase_pair"),
    )
    op.create_index(
        "ix_resource_purchases_buyer_user_id", "resource_purchases", ["buyer_user_id"], unique=False
    )
    op.create_index(
        "ix_resource_purchases_resource_id", "resource_purchases", ["resource_id"], unique=False
    )
    op.create_index(
        "ix_resource_purchases_transaction_ref",
        "resource_purchases",
        ["transaction_ref"],
        unique=True,
    )
    op.create_index(
        "ix_resource_purchases_status", "resource_purchases", ["status"], unique=False
    )


def downgrade() -> None:
    op.drop_table("resource_purchases")
    op.drop_index("ix_resources_is_featured", table_name="resources")
    op.drop_index("ix_resources_is_trending", table_name="resources")
    op.drop_index("ix_resources_study_level_id", table_name="resources")
    op.drop_column("resources", "is_featured")
    op.drop_column("resources", "is_trending")
    op.drop_column("resources", "preview_pages")
    op.drop_column("resources", "whats_included")
    op.drop_column("resources", "semester")
    op.drop_column("resources", "language")
    op.drop_column("resources", "format")
    op.drop_column("resources", "study_level_id")
