"""Add is_read column to suggestions table."""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "suggestions",
        sa.Column("is_read", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_index("ix_suggestions_is_read", "suggestions", ["is_read"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_suggestions_is_read", table_name="suggestions")
    op.drop_column("suggestions", "is_read")
