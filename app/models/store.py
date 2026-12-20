from __future__ import annotations

from datetime import datetime
from enum import Enum as PythonEnum

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    false,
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
    study_level_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("study_levels.id", ondelete="SET NULL"), index=True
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
    format: Mapped[str] = mapped_column(String(20), default="PDF", server_default="PDF")
    language: Mapped[str] = mapped_column(String(40), default="English", server_default="English")
    semester: Mapped[str | None] = mapped_column(String(60))
    whats_included: Mapped[str | None] = mapped_column(Text)
    preview_pages: Mapped[str | None] = mapped_column(Text)
    file_key: Mapped[str | None] = mapped_column(String(255))
    file_original_name: Mapped[str | None] = mapped_column(String(255))
    file_size_bytes: Mapped[int | None] = mapped_column(Integer)
    thumbnail_key: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(
        String(30), default=ResourceStatus.DRAFT.value, server_default="draft", index=True
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    moderated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    moderated_by_user_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    is_trending: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), index=True
    )
    is_featured: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), index=True
    )
    sales_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    downloads_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    rating_avg: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    reviews_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    seller: Mapped[User] = relationship(foreign_keys=[seller_id], lazy="selectin")  # noqa: F821
    moderator: Mapped[User | None] = relationship(foreign_keys=[moderated_by_user_id], lazy="selectin")  # noqa: F821
    institution: Mapped[Institution | None] = relationship(lazy="selectin")  # noqa: F821
    subject: Mapped[Subject | None] = relationship(lazy="selectin")  # noqa: F821
    study_level: Mapped[StudyLevel | None] = relationship(lazy="selectin")  # noqa: F821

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


class ResourcePurchase(TimestampMixin, Base):
    __tablename__ = "resource_purchases"
    __table_args__ = (
        UniqueConstraint("buyer_user_id", "resource_id", name="uq_resource_purchase_pair"),
    )

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    buyer_user_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    resource_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("resources.id", ondelete="CASCADE"), index=True
    )
    amount_paid: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    payment_method: Mapped[str] = mapped_column(String(30), default="bKash", server_default="bKash")
    transaction_ref: Mapped[str | None] = mapped_column(String(120), unique=True, index=True)
    status: Mapped[str] = mapped_column(
        String(30), default="completed", server_default="completed", index=True
    )

    buyer: Mapped[User] = relationship(lazy="raise")  # noqa: F821
    resource: Mapped[StoreResource] = relationship(lazy="raise")


class PaymentTransaction(TimestampMixin, Base):
    __tablename__ = "payment_transactions"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    buyer_user_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    resource_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("resources.id", ondelete="CASCADE"), index=True
    )
    merchant_transaction_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    customer_order_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    eps_transaction_id: Mapped[str | None] = mapped_column(String(120), index=True)
    gateway: Mapped[str] = mapped_column(String(20), default="EPS", server_default="EPS")
    amount: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(10), default="BDT", server_default="BDT")
    status: Mapped[str] = mapped_column(
        String(30), default="pending", server_default="pending", index=True
    )
    financial_entity: Mapped[str | None] = mapped_column(String(80))
    transaction_type: Mapped[str | None] = mapped_column(String(40))
    eps_transaction_date: Mapped[str | None] = mapped_column(String(80))
    error_code: Mapped[str | None] = mapped_column(String(40))
    error_message: Mapped[str | None] = mapped_column(Text)
    redirect_url: Mapped[str | None] = mapped_column(Text)
    raw_init_response: Mapped[str | None] = mapped_column(Text)
    raw_verify_response: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    buyer: Mapped[User] = relationship(lazy="raise")  # noqa: F821
    resource: Mapped[StoreResource] = relationship(lazy="selectin")


class WithdrawalStatus(str, PythonEnum):
    APPROVAL_PENDING = "Approval Pending"
    REQUEST_APPROVED = "Request Approved"
    TRANSFER_IN_PROGRESS = "Transfer In Progress"
    COMPLETE = "Complete"


class WithdrawalRequest(TimestampMixin, Base):
    __tablename__ = "withdrawal_requests"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    amount: Mapped[int] = mapped_column(Integer)
    payout_method: Mapped[str] = mapped_column(String(30))
    payout_account: Mapped[str] = mapped_column(String(150))
    status: Mapped[str] = mapped_column(
        String(40),
        default=WithdrawalStatus.APPROVAL_PENDING.value,
        server_default=WithdrawalStatus.APPROVAL_PENDING.value,
        index=True,
    )
    policy_acknowledged: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    reference_code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    proof_image_key: Mapped[str | None] = mapped_column(String(255))
    student_note: Mapped[str | None] = mapped_column(Text)
    admin_note: Mapped[str | None] = mapped_column(Text)

    user: Mapped[User] = relationship(lazy="raise")  # noqa: F821
