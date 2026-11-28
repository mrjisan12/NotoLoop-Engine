from __future__ import annotations

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, false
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
    department: Mapped[str | None] = mapped_column(String(150))
    academic_year: Mapped[str | None] = mapped_column(String(50))
    student_id_number: Mapped[str | None] = mapped_column(String(60))
    profile_photo: Mapped[str | None] = mapped_column(String(255))
    bio: Mapped[str | None] = mapped_column(Text)

    # Store & Creator Hub fields
    has_store: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    store_name: Mapped[str | None] = mapped_column(String(150))
    store_slug: Mapped[str | None] = mapped_column(String(60), unique=True, index=True)
    store_tagline: Mapped[str | None] = mapped_column(String(200))
    store_bio: Mapped[str | None] = mapped_column(Text)
    store_banner: Mapped[str | None] = mapped_column(String(255))
    focus_courses: Mapped[str | None] = mapped_column(String(255))
    is_store_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    # Receiving Payment Account fields
    payout_method: Mapped[str | None] = mapped_column(String(30))
    payout_wallet: Mapped[str | None] = mapped_column(String(30))
    bank_account_name: Mapped[str | None] = mapped_column(String(150))
    bank_account_number: Mapped[str | None] = mapped_column(String(60))
    bank_name: Mapped[str | None] = mapped_column(String(120))
    bank_district: Mapped[str | None] = mapped_column(String(100))
    bank_branch: Mapped[str | None] = mapped_column(String(120))
    bank_phone: Mapped[str | None] = mapped_column(String(30))

    # Wallet & Future Profile Metadata
    wallet_balance: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    address: Mapped[str | None] = mapped_column(String(255))
    city: Mapped[str | None] = mapped_column(String(100))
    website_url: Mapped[str | None] = mapped_column(String(255))
    facebook_url: Mapped[str | None] = mapped_column(String(255))
    linkedin_url: Mapped[str | None] = mapped_column(String(255))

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
