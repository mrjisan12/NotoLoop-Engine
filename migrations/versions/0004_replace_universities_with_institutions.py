"""Replace demo universities/study levels with structured study levels and institutions.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

STUDY_LEVELS = (
    ("university", "University", "Undergraduate, Graduate & Masters", "Higher Ed", 1),
    ("olevel", "O Level (Cambridge / Edexcel)", "IGCSE & GCE Ordinary Level", "English Medium", 2),
    ("alevel", "A Level (Cambridge / Edexcel)", "IAL & GCE Advanced Level", "English Medium", 3),
    ("college", "College (HSC)", "Higher Secondary Certificate", "HSC", 4),
    ("school", "School (Class 6 - 10)", "Secondary School Certificate (SSC)", "SSC", 5),
)


def upgrade() -> None:
    # 1. Enrich study_levels and replace demo rows.
    op.add_column("study_levels", sa.Column("code", sa.String(30), nullable=True))
    op.add_column("study_levels", sa.Column("subtitle", sa.String(200), nullable=True))
    op.add_column("study_levels", sa.Column("badge", sa.String(80), nullable=True))
    op.add_column(
        "study_levels",
        sa.Column("sort_order", sa.SmallInteger(), nullable=False, server_default="0"),
    )

    study_levels_table = sa.table(
        "study_levels",
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("subtitle", sa.String),
        sa.column("badge", sa.String),
        sa.column("sort_order", sa.SmallInteger),
        sa.column("is_active", sa.Boolean),
    )

    conn = op.get_bind()
    for code, name, subtitle, badge, sort_order in STUDY_LEVELS:
        existing_id = conn.execute(
            sa.text("SELECT id FROM study_levels WHERE lower(name) = lower(:name)"),
            {"name": name},
        ).scalar()
        if existing_id is None:
            conn.execute(
                study_levels_table.insert().values(
                    code=code,
                    name=name,
                    subtitle=subtitle,
                    badge=badge,
                    sort_order=sort_order,
                    is_active=True,
                )
            )
        else:
            conn.execute(
                sa.text(
                    "UPDATE study_levels SET code = :code, subtitle = :subtitle, "
                    "badge = :badge, sort_order = :sort_order WHERE id = :id"
                ),
                {"id": existing_id, "code": code, "subtitle": subtitle, "badge": badge, "sort_order": sort_order},
            )

    # Re-map any existing profile links away from legacy demo study levels.
    conn.execute(
        sa.text("""
            UPDATE user_profiles
            SET study_level_id = (
                SELECT id FROM study_levels
                WHERE code = CASE (SELECT lower(name) FROM study_levels s WHERE s.id = user_profiles.study_level_id)
                    WHEN 'high school' THEN 'school'
                    ELSE 'university'
                END
            )
            WHERE study_level_id IN (
                SELECT id FROM study_levels WHERE code IS NULL
            )
        """)
    )
    conn.execute(sa.text("DELETE FROM study_levels WHERE code IS NULL"))

    op.alter_column("study_levels", "code", existing_type=sa.String(30), nullable=False)
    op.create_index("ix_study_levels_code", "study_levels", ["code"], unique=True)

    # 2. Replace universities with institutions.
    op.drop_constraint(
        "fk_user_profiles_university_id_universities", "user_profiles", type_="foreignkey"
    )
    op.alter_column(
        "user_profiles",
        "university_id",
        new_column_name="institution_id",
        existing_type=sa.BigInteger(),
        existing_nullable=True,
    )

    op.drop_index("uq_universities_name_lower", table_name="universities")
    op.rename_table("universities", "institutions")
    conn.execute(
        sa.text("""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'universities_pkey') THEN
                    ALTER TABLE institutions RENAME CONSTRAINT universities_pkey TO institutions_pkey;
                ELSIF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'pk_universities') THEN
                    ALTER TABLE institutions RENAME CONSTRAINT pk_universities TO pk_institutions;
                END IF;
            END $$;
        """)
    )
    op.alter_column(
        "institutions",
        "acronym",
        new_column_name="short_name",
        existing_type=sa.String(30),
        type_=sa.String(50),
        existing_nullable=True,
    )

    op.add_column("institutions", sa.Column("study_level_id", sa.BigInteger(), nullable=True))
    op.add_column("institutions", sa.Column("slug", sa.String(80), nullable=True))
    op.add_column("institutions", sa.Column("category", sa.String(100), nullable=True))
    op.add_column("institutions", sa.Column("location", sa.String(150), nullable=True))
    op.add_column(
        "institutions",
        sa.Column("is_popular", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "institutions",
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column("institutions", sa.Column("suggested_by_user_id", sa.BigInteger(), nullable=True))

    conn.execute(
        sa.text("""
            UPDATE institutions
            SET study_level_id = (SELECT id FROM study_levels WHERE code = 'university'),
                slug = CASE
                    WHEN short_name IS NOT NULL AND length(trim(short_name)) > 0
                    THEN lower(regexp_replace(trim(short_name), '[^a-zA-Z0-9]+', '_', 'g')) || '_' || id::text
                    ELSE 'inst_' || id::text
                END
        """)
    )

    op.alter_column("institutions", "study_level_id", existing_type=sa.BigInteger(), nullable=False)
    op.alter_column("institutions", "slug", existing_type=sa.String(80), nullable=False)

    op.create_index("ix_institutions_study_level_id", "institutions", ["study_level_id"], unique=False)
    op.create_index("ix_institutions_slug", "institutions", ["slug"], unique=True)
    op.create_index(
        "uq_institutions_level_name_lower",
        "institutions",
        ["study_level_id", sa.text("lower(name)")],
        unique=True,
    )
    op.create_foreign_key(
        "fk_institutions_study_level_id_study_levels",
        "institutions",
        "study_levels",
        ["study_level_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_institutions_suggested_by_user_id_users",
        "institutions",
        "users",
        ["suggested_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_user_profiles_institution_id_institutions",
        "user_profiles",
        "institutions",
        ["institution_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    # 3. Migrate universities:* permissions to institutions:*.
    conn.execute(
        sa.text("""
            UPDATE permissions
            SET name = replace(name, 'universities:', 'institutions:'),
                display_name = replace(display_name, 'Universities', 'Institutions'),
                module = 'Institutions'
            WHERE name LIKE 'universities:%'
              AND NOT EXISTS (
                  SELECT 1 FROM permissions p2
                  WHERE p2.name = replace(permissions.name, 'universities:', 'institutions:')
              )
        """)
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_user_profiles_institution_id_institutions", "user_profiles", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_institutions_suggested_by_user_id_users", "institutions", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_institutions_study_level_id_study_levels", "institutions", type_="foreignkey"
    )
    op.drop_index("uq_institutions_level_name_lower", table_name="institutions")
    op.drop_index("ix_institutions_slug", table_name="institutions")
    op.drop_index("ix_institutions_study_level_id", table_name="institutions")

    for col in (
        "suggested_by_user_id",
        "is_verified",
        "is_popular",
        "location",
        "category",
        "slug",
        "study_level_id",
    ):
        op.drop_column("institutions", col)

    op.alter_column(
        "institutions",
        "short_name",
        new_column_name="acronym",
        existing_type=sa.String(50),
        type_=sa.String(30),
        existing_nullable=True,
    )
    op.get_bind().execute(
        sa.text("""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'institutions_pkey') THEN
                    ALTER TABLE institutions RENAME CONSTRAINT institutions_pkey TO universities_pkey;
                ELSIF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'pk_institutions') THEN
                    ALTER TABLE institutions RENAME CONSTRAINT pk_institutions TO pk_universities;
                END IF;
            END $$;
        """)
    )
    op.rename_table("institutions", "universities")
    op.create_index("uq_universities_name_lower", "universities", [sa.text("lower(name)")], unique=True)

    op.alter_column(
        "user_profiles",
        "institution_id",
        new_column_name="university_id",
        existing_type=sa.BigInteger(),
        existing_nullable=True,
    )
    op.create_foreign_key(
        "fk_user_profiles_university_id_universities",
        "user_profiles",
        "universities",
        ["university_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.drop_index("ix_study_levels_code", table_name="study_levels")
    op.drop_column("study_levels", "sort_order")
    op.drop_column("study_levels", "badge")
    op.drop_column("study_levels", "subtitle")
    op.drop_column("study_levels", "code")
