from __future__ import annotations

from enum import Enum as PythonEnum

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BIGINT, Base, TimestampMixin


class ResourceDocType(str, PythonEnum):
    NOTES = "Notes"
    QUESTION_BANK = "Question Bank"
    PAST_PAPER = "Past Paper"
    STUDY_GUIDE = "Study Guide"
    FORMULA_SHEET = "Formula Sheet"


class ResourceStatus(str, PythonEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    PUBLISHED = "published"
    UNLISTED = "unlisted"
    REJECTED = "rejected"


class StoreResource(TimestampMixin, Base):
    __tablename__ = "resources"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    seller_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    institution_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("institutions.id", ondelete="SET NULL"), index=True
    )
    subject_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("subjects.id", ondelete="SET NULL"), index=True
    )
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(220))
    course_code: Mapped[str | None] = mapped_column(String(40), index=True)
    course_name: Mapped[str | None] = mapped_column(String(150))
    department: Mapped[str | None] = mapped_column(String(150))
    doc_type: Mapped[str] = mapped_column(
        String(40), default=ResourceDocType.NOTES.value, server_default="Notes", index=True
    )
    description: Mapped[str | None] = mapped_column(Text)
    price: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    original_price: Mapped[int | None] = mapped_column(Integer)
    page_count: Mapped[int | None] = mapped_column(Integer)
    file_key: Mapped[str | None] = mapped_column(String(255))
    thumbnail_key: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(
        String(30), default=ResourceStatus.DRAFT.value, server_default="draft", index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    sales_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    downloads_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    rating_avg: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    reviews_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    seller: Mapped[User] = relationship(lazy="selectin")  # noqa: F821
    institution: Mapped[Institution | None] = relationship(lazy="selectin")  # noqa: F821
    subject: Mapped[Subject | None] = relationship(lazy="selectin")  # noqa: F821

    def __str__(self) -> str:
        return self.title


class StoreReview(TimestampMixin, Base):
    __tablename__ = "store_reviews"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    store_owner_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    reviewer_user_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    resource_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("resources.id", ondelete="SET NULL"), index=True
    )
    reviewer_name: Mapped[str] = mapped_column(String(150))
    reviewer_institution: Mapped[str | None] = mapped_column(String(150))
    resource_title: Mapped[str | None] = mapped_column(String(220))
    rating: Mapped[int] = mapped_column(SmallInteger)
    comment: Mapped[str] = mapped_column(Text)
    is_verified_purchase: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())

    store_owner: Mapped[User] = relationship(  # noqa: F821
        foreign_keys=[store_owner_id], lazy="raise"
    )
    reviewer: Mapped[User | None] = relationship(  # noqa: F821
        foreign_keys=[reviewer_user_id], lazy="selectin"
    )
    resource: Mapped[StoreResource | None] = relationship(lazy="selectin")

    def __str__(self) -> str:
        return f"Review #{self.id} ({self.rating}★)"


class StoreFollow(TimestampMixin, Base):
    __tablename__ = "store_follows"
    __table_args__ = (
        UniqueConstraint("store_owner_id", "follower_user_id", name="uq_store_follow_pair"),
    )

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    store_owner_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    follower_user_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )


class StoreMessage(TimestampMixin, Base):
    __tablename__ = "store_messages"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    store_owner_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    sender_user_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    sender_name: Mapped[str] = mapped_column(String(150))
    sender_email: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str | None] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
