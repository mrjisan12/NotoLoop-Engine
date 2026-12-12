"""Drop student_id_number column from user_profiles."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("user_profiles", "student_id_number")


def downgrade() -> None:
    op.add_column(
        "user_profiles",
        sa.Column("student_id_number", sa.String(length=60), nullable=True),
    )
