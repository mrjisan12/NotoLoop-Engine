from __future__ import annotations

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BIGINT, Base, TimestampMixin


class StudyLevel(TimestampMixin, Base):
    __tablename__ = "study_levels"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(150))
    subtitle: Mapped[str | None] = mapped_column(String(200))
    badge: Mapped[str | None] = mapped_column(String(80))
    sort_order: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())

    institutions: Mapped[list[Institution]] = relationship(
        back_populates="study_level", lazy="raise", passive_deletes=True
    )

    __table_args__ = (Index("uq_study_levels_name_lower", func.lower(name), unique=True),)

    def __str__(self) -> str:
        return self.name


class Institution(TimestampMixin, Base):
    __tablename__ = "institutions"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    study_level_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("study_levels.id", ondelete="RESTRICT"), index=True
    )
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    short_name: Mapped[str | None] = mapped_column(String(50))
    category: Mapped[str | None] = mapped_column(String(100))
    location: Mapped[str | None] = mapped_column(String(150))
    logo: Mapped[str | None] = mapped_column(String(255))
    is_popular: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_verified: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    suggested_by_user_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="SET NULL")
    )

    study_level: Mapped[StudyLevel] = relationship(back_populates="institutions", lazy="selectin")

    __table_args__ = (
        Index("uq_institutions_level_name_lower", study_level_id, func.lower(name), unique=True),
    )

    def __str__(self) -> str:
        return f"{self.name} ({self.short_name})" if self.short_name else self.name


class Subject(TimestampMixin, Base):
    __tablename__ = "subjects"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())

    __table_args__ = (Index("uq_subjects_name_lower", func.lower(name), unique=True),)

    def __str__(self) -> str:
        return self.name


class DocumentType(TimestampMixin, Base):
    __tablename__ = "document_types"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(String(255))
    sort_order: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())

    __table_args__ = (Index("uq_document_types_name_lower", func.lower(name), unique=True),)

    def __str__(self) -> str:
        return self.name
