"""Add document_types table for fixed admin-managed document types.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    document_types_table = op.create_table(
        "document_types",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("slug", sa.String(60), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("description", sa.String(255), nullable=True),
        sa.Column("sort_order", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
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
    op.create_index("ix_document_types_slug", "document_types", ["slug"], unique=True)
    op.create_index(
        "uq_document_types_name_lower",
        "document_types",
        [sa.func.lower(sa.column("name"))],
        unique=True,
    )

    op.bulk_insert(
        document_types_table,
        [
            {
                "slug": "notes",
                "name": "Notes",
                "description": "Lecture notes, class summaries, and chapter explanations",
                "sort_order": 1,
                "is_active": True,
            },
            {
                "slug": "question_bank",
                "name": "Question Bank",
                "description": "Topic-wise practice problems and solved question collections",
                "sort_order": 2,
                "is_active": True,
            },
            {
                "slug": "past_paper",
                "name": "Past Paper",
                "description": "Previous midterm and final exam papers with solutions",
                "sort_order": 3,
                "is_active": True,
            },
            {
                "slug": "study_guide",
                "name": "Study Guide",
                "description": "Structured course revision guides and exam roadmaps",
                "sort_order": 4,
                "is_active": True,
            },
            {
                "slug": "formula_sheet",
                "name": "Formula Sheet",
                "description": "Condensed formula, equation, and quick-reference sheets",
                "sort_order": 5,
                "is_active": True,
            },
        ],
    )


def downgrade() -> None:
    op.drop_index("uq_document_types_name_lower", table_name="document_types")
    op.drop_index("ix_document_types_slug", table_name="document_types")
    op.drop_table("document_types")
