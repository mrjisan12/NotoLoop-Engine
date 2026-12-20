"""Add chatbot_faqs table for NotoLoop AI chatbot knowledge base."""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chatbot_faqs",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column("code", sa.String(length=40), nullable=True),
        sa.Column("category", sa.String(length=120), nullable=False),
        sa.Column("question", sa.String(length=500), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("keywords", sa.Text(), nullable=True),
        sa.Column("action_label", sa.String(length=80), nullable=True),
        sa.Column("action_url", sa.String(length=255), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )
    op.create_index("ix_chatbot_faqs_code", "chatbot_faqs", ["code"], unique=True)
    op.create_index("ix_chatbot_faqs_category", "chatbot_faqs", ["category"], unique=False)
    op.create_index("ix_chatbot_faqs_is_active", "chatbot_faqs", ["is_active"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_chatbot_faqs_is_active", table_name="chatbot_faqs")
    op.drop_index("ix_chatbot_faqs_category", table_name="chatbot_faqs")
    op.drop_index("ix_chatbot_faqs_code", table_name="chatbot_faqs")
    op.drop_table("chatbot_faqs")
