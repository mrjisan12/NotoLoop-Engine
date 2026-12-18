"""Add payment_transactions table for EPS gateway payments."""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payment_transactions",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column(
            "buyer_user_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "resource_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
        ),
        sa.Column("merchant_transaction_id", sa.String(length=64), nullable=False),
        sa.Column("customer_order_id", sa.String(length=64), nullable=False),
        sa.Column("eps_transaction_id", sa.String(length=120), nullable=True),
        sa.Column("gateway", sa.String(length=20), server_default="EPS", nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=10), server_default="BDT", nullable=False),
        sa.Column("status", sa.String(length=30), server_default="pending", nullable=False),
        sa.Column("financial_entity", sa.String(length=80), nullable=True),
        sa.Column("transaction_type", sa.String(length=40), nullable=True),
        sa.Column("eps_transaction_date", sa.String(length=80), nullable=True),
        sa.Column("error_code", sa.String(length=40), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("redirect_url", sa.Text(), nullable=True),
        sa.Column("raw_init_response", sa.Text(), nullable=True),
        sa.Column("raw_verify_response", sa.Text(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["buyer_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resource_id"], ["resources.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("merchant_transaction_id"),
        sa.UniqueConstraint("customer_order_id"),
    )
    op.create_index(
        op.f("ix_payment_transactions_buyer_user_id"),
        "payment_transactions",
        ["buyer_user_id"],
    )
    op.create_index(
        op.f("ix_payment_transactions_resource_id"),
        "payment_transactions",
        ["resource_id"],
    )
    op.create_index(
        op.f("ix_payment_transactions_eps_transaction_id"),
        "payment_transactions",
        ["eps_transaction_id"],
    )
    op.create_index(
        op.f("ix_payment_transactions_status"),
        "payment_transactions",
        ["status"],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_payment_transactions_status"), table_name="payment_transactions")
    op.drop_index(
        op.f("ix_payment_transactions_eps_transaction_id"), table_name="payment_transactions"
    )
    op.drop_index(op.f("ix_payment_transactions_resource_id"), table_name="payment_transactions")
    op.drop_index(op.f("ix_payment_transactions_buyer_user_id"), table_name="payment_transactions")
    op.drop_table("payment_transactions")
