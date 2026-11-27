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
    university_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("universities.id", ondelete="RESTRICT")
    )
    subject_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("subjects.id", ondelete="RESTRICT")
    )
    profile_photo: Mapped[str | None] = mapped_column(String(255))
    academic_year: Mapped[str | None] = mapped_column(String(50))
    bio: Mapped[str | None] = mapped_column(Text)
    user: Mapped[User] = relationship(back_populates="profile", lazy="selectin")  # noqa: F821
    level: Mapped[StudyLevel | None] = relationship(lazy="selectin")  # noqa: F821
    university: Mapped[University | None] = relationship(lazy="selectin")  # noqa: F821
    subject: Mapped[Subject | None] = relationship(lazy="selectin")  # noqa: F821

    @property
    def study_level(self) -> str | None:
        """Compatibility label for clients using the original student API."""
        return self.level.name.lower().replace(" ", "_") if self.level else None

    def __str__(self) -> str:
        return f"Profile #{self.id}"
