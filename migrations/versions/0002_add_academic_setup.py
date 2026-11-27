"""Add academic setup tables and migrate profile choices to foreign keys.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    for table, length in [("study_levels", 150), ("universities", 200), ("subjects", 150)]:
        columns = [
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column("name", sa.String(length), nullable=False),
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
        ]
        if table == "universities":
            columns.append(sa.Column("acronym", sa.String(30), nullable=True))
        op.create_table(table, *columns)
        op.create_index(f"uq_{table}_name_lower", table, [sa.text("lower(name)")], unique=True)

    op.execute("""INSERT INTO study_levels (name) VALUES
        ('Undergraduate'), ('Postgraduate'), ('High School'), ('Other')""")
    op.add_column("user_profiles", sa.Column("study_level_id", sa.BigInteger(), nullable=True))
    op.execute("""UPDATE user_profiles SET study_level_id = (
        SELECT id FROM study_levels WHERE name = CASE user_profiles.study_level::text
            WHEN 'undergraduate' THEN 'Undergraduate' WHEN 'postgraduate' THEN 'Postgraduate'
            WHEN 'high_school' THEN 'High School' WHEN 'other' THEN 'Other' END
    ) WHERE study_level IS NOT NULL""")
    for table, column, label in [
        ("universities", "university_id", "university"),
        ("subjects", "subject_id", "subject"),
    ]:
        # Keep earlier manually entered IDs instead of discarding profile data.
        op.execute(f"""INSERT INTO {table} (id, name, is_active)
            SELECT DISTINCT {column}, 'Imported {label} #' || {column}::text, false
            FROM user_profiles WHERE {column} IS NOT NULL""")
        op.execute(f"""SELECT setval(pg_get_serial_sequence('{table}', 'id'),
            GREATEST(COALESCE((SELECT MAX(id) FROM {table}), 1), 1),
            EXISTS(SELECT 1 FROM {table} WHERE id >= 1))""")
    for column, table in [
        ("study_level_id", "study_levels"),
        ("university_id", "universities"),
        ("subject_id", "subjects"),
    ]:
        op.create_foreign_key(
            op.f(f"fk_user_profiles_{column}_{table}"),
            "user_profiles",
            table,
            [column],
            ["id"],
            ondelete="RESTRICT",
        )
    op.drop_column("user_profiles", "study_level")
    postgresql.ENUM(name="study_level").drop(op.get_bind(), checkfirst=True)


def downgrade():
    legacy = postgresql.ENUM(
        "undergraduate", "postgraduate", "high_school", "other", name="study_level"
    )
    legacy.create(op.get_bind(), checkfirst=True)
    op.add_column("user_profiles", sa.Column("study_level", legacy, nullable=True))
    op.execute("""UPDATE user_profiles SET study_level = (
        SELECT (CASE lower(name)
            WHEN 'undergraduate' THEN 'undergraduate' WHEN 'postgraduate' THEN 'postgraduate'
            WHEN 'high school' THEN 'high_school' ELSE 'other' END)::study_level
        FROM study_levels WHERE study_levels.id = user_profiles.study_level_id
    ) WHERE study_level_id IS NOT NULL""")
    for column, table in [
        ("study_level_id", "study_levels"),
        ("university_id", "universities"),
        ("subject_id", "subjects"),
    ]:
        op.drop_constraint(
            op.f(f"fk_user_profiles_{column}_{table}"), "user_profiles", type_="foreignkey"
        )
    op.drop_column("user_profiles", "study_level_id")
    for table in ("subjects", "universities", "study_levels"):
        op.drop_table(table)
