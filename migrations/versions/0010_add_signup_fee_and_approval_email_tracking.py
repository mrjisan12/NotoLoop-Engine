"""Add signup fee tracking and approval email timestamp on users, plus NOTOFREE referral seed."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("signup_fee_amount", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column(
            "registration_payment_status",
            sa.String(length=24),
            server_default="free",
            nullable=False,
        ),
    )
    op.add_column(
        "users",
        sa.Column("registration_payment_reference", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("approval_email_sent_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.execute(
        sa.text(
            """
            INSERT INTO referral_codes (code, description, bonus_amount, is_active, created_at, updated_at)
            SELECT 'NOTOFREE', 'Official NotoLoop free-signup referral code', 0, true, NOW(), NOW()
            WHERE NOT EXISTS (SELECT 1 FROM referral_codes WHERE code = 'NOTOFREE')
            """
        )
    )


def downgrade() -> None:
    op.drop_column("users", "approval_email_sent_at")
    op.drop_column("users", "registration_payment_reference")
    op.drop_column("users", "registration_payment_status")
    op.drop_column("users", "signup_fee_amount")
