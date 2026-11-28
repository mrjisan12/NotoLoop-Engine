from __future__ import annotations

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BIGINT, Base, TimestampMixin


class UserProfile(TimestampMixin, Base):
    __tablename__ = "user_profiles"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    study_level_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("study_levels.id", ondelete="RESTRICT")
    )
    institution_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("institutions.id", ondelete="RESTRICT")
    )
    subject_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("subjects.id", ondelete="RESTRICT")
    )
    profile_photo: Mapped[str | None] = mapped_column(String(255))
    academic_year: Mapped[str | None] = mapped_column(String(50))
    bio: Mapped[str | None] = mapped_column(Text)
    user: Mapped[User] = relationship(back_populates="profile", lazy="selectin")  # noqa: F821
    level: Mapped[StudyLevel | None] = relationship(lazy="selectin")  # noqa: F821
    institution: Mapped[Institution | None] = relationship(lazy="selectin")  # noqa: F821
    subject: Mapped[Subject | None] = relationship(lazy="selectin")  # noqa: F821

    @property
    def study_level(self) -> str | None:
        """Study level code matching frontend StudyLevel values (e.g. university, olevel)."""
        return self.level.code if self.level else None

    @property
    def institution_slug(self) -> str | None:
        return self.institution.slug if self.institution else None

    @property
    def institution_name(self) -> str | None:
        return self.institution.name if self.institution else None

    def __str__(self) -> str:
        return f"Profile #{self.id}"
