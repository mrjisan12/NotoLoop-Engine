"""Add is_store_published on user_profiles and withdrawal_requests table."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "user_profiles",
        sa.Column("is_store_published", sa.Boolean(), server_default=sa.true(), nullable=False),
    )

    op.create_table(
        "withdrawal_requests",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("payout_method", sa.String(length=30), nullable=False),
        sa.Column("payout_account", sa.String(length=150), nullable=False),
        sa.Column("status", sa.String(length=40), server_default="Approval Pending", nullable=False),
        sa.Column("policy_acknowledged", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("reference_code", sa.String(length=40), nullable=False),
        sa.Column("proof_image_key", sa.String(length=255), nullable=True),
        sa.Column("admin_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference_code"),
    )
    op.create_index("ix_withdrawal_requests_user_id", "withdrawal_requests", ["user_id"])
    op.create_index("ix_withdrawal_requests_status", "withdrawal_requests", ["status"])
    op.create_index("ix_withdrawal_requests_reference_code", "withdrawal_requests", ["reference_code"])


def downgrade() -> None:
    op.drop_index("ix_withdrawal_requests_reference_code", table_name="withdrawal_requests")
    op.drop_index("ix_withdrawal_requests_status", table_name="withdrawal_requests")
    op.drop_index("ix_withdrawal_requests_user_id", table_name="withdrawal_requests")
    op.drop_table("withdrawal_requests")
    op.drop_column("user_profiles", "is_store_published")
