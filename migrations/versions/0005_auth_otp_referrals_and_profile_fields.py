"""Add referral codes, refresh tokens, user verification/approval flags, and extended profile fields.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "referral_codes",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("description", sa.String(255), nullable=True),
        sa.Column("bonus_amount", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_uses", sa.Integer(), nullable=True),
        sa.Column("used_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
    )
    op.create_index("ix_referral_codes_code", "referral_codes", ["code"], unique=True)
    op.create_index(
        "uq_referral_codes_code_upper", "referral_codes", [sa.text("upper(code)")], unique=True
    )

    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"], unique=False)
    op.create_index("ix_refresh_tokens_token_hash", "refresh_tokens", ["token_hash"], unique=True)

    # Users table additions
    op.add_column(
        "users", sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.add_column(
        "users",
        sa.Column("is_profile_approved", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "users",
        sa.Column(
            "profile_approval_status",
            sa.String(30),
            nullable=False,
            server_default="incomplete",
        ),
    )
    op.add_column(
        "users", sa.Column("profile_submitted_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "users", sa.Column("profile_approved_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "users", sa.Column("profile_rejection_reason", sa.String(500), nullable=True)
    )
    op.add_column(
        "users", sa.Column("signup_referral_code_id", sa.BigInteger(), nullable=True)
    )
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        "fk_users_signup_referral_code_id_referral_codes",
        "users",
        "referral_codes",
        ["signup_referral_code_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # Preserve existing active/verified accounts when upgrading.
    op.execute(
        "UPDATE users SET is_verified = true WHERE email_verified_at IS NOT NULL OR status = 'active'"
    )

    # User profiles additions
    for name, col_type in [
        ("department", sa.String(150)),
        ("student_id_number", sa.String(60)),
        ("store_name", sa.String(150)),
        ("store_slug", sa.String(60)),
        ("store_tagline", sa.String(200)),
        ("store_bio", sa.Text()),
        ("store_banner", sa.String(255)),
        ("focus_courses", sa.String(255)),
        ("payout_method", sa.String(30)),
        ("payout_wallet", sa.String(30)),
        ("bank_account_name", sa.String(150)),
        ("bank_account_number", sa.String(60)),
        ("bank_name", sa.String(120)),
        ("bank_district", sa.String(100)),
        ("bank_branch", sa.String(120)),
        ("bank_phone", sa.String(30)),
        ("address", sa.String(255)),
        ("city", sa.String(100)),
        ("website_url", sa.String(255)),
        ("facebook_url", sa.String(255)),
        ("linkedin_url", sa.String(255)),
    ]:
        op.add_column("user_profiles", sa.Column(name, col_type, nullable=True))

    op.add_column(
        "user_profiles",
        sa.Column("has_store", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "user_profiles",
        sa.Column("is_store_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "user_profiles",
        sa.Column("wallet_balance", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_user_profiles_store_slug", "user_profiles", ["store_slug"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_user_profiles_store_slug", table_name="user_profiles")
    for col in (
        "wallet_balance",
        "is_store_verified",
        "has_store",
        "linkedin_url",
        "facebook_url",
        "website_url",
        "city",
        "address",
        "bank_phone",
        "bank_branch",
        "bank_district",
        "bank_name",
        "bank_account_number",
        "bank_account_name",
        "payout_wallet",
        "payout_method",
        "focus_courses",
        "store_banner",
        "store_bio",
        "store_tagline",
        "store_slug",
        "store_name",
        "student_id_number",
        "department",
    ):
        op.drop_column("user_profiles", col)

    op.drop_constraint(
        "fk_users_signup_referral_code_id_referral_codes", "users", type_="foreignkey"
    )
    for col in (
        "last_login_at",
        "signup_referral_code_id",
        "profile_rejection_reason",
        "profile_approved_at",
        "profile_submitted_at",
        "profile_approval_status",
        "is_profile_approved",
        "is_verified",
    ):
        op.drop_column("users", col)

    op.drop_index("ix_refresh_tokens_token_hash", table_name="refresh_tokens")
    op.drop_index("ix_refresh_tokens_user_id", table_name="refresh_tokens")
    op.drop_table("refresh_tokens")

    op.drop_index("uq_referral_codes_code_upper", table_name="referral_codes")
    op.drop_index("ix_referral_codes_code", table_name="referral_codes")
    op.drop_table("referral_codes")
