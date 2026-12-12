from __future__ import annotations

from datetime import datetime
from enum import Enum as PythonEnum

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Table,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BIGINT, Base, TimestampMixin


class UserStatus(str, PythonEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    SUSPENDED = "suspended"
    PENDING = "pending"


user_roles = Table(
    "user_roles",
    Base.metadata,
    Column("user_id", BIGINT, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", BIGINT, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
)


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    full_name: Mapped[str] = mapped_column(String(150))
    username: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    phone_no: Mapped[str | None] = mapped_column(String(20))
    password: Mapped[str] = mapped_column(String(255))
    status: Mapped[UserStatus] = mapped_column(
        Enum(UserStatus, name="user_status", values_callable=lambda e: [v.value for v in e]),
        default=UserStatus.ACTIVE,
        server_default="active",
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_profile_approved: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    profile_approval_status: Mapped[str] = mapped_column(
        String(30), default="incomplete", server_default="incomplete"
    )
    profile_submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    profile_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    profile_rejection_reason: Mapped[str | None] = mapped_column(String(500))
    referral_code: Mapped[str | None] = mapped_column(String(20), unique=True)
    referred_by_user_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="SET NULL")
    )
    signup_referral_code_id: Mapped[int | None] = mapped_column(
        BIGINT, ForeignKey("referral_codes.id", ondelete="SET NULL")
    )
    signup_fee_amount: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    registration_payment_status: Mapped[str] = mapped_column(
        String(24), default="free", server_default="free", nullable=False
    )
    registration_payment_reference: Mapped[str | None] = mapped_column(String(120))
    approval_email_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    roles: Mapped[list[Role]] = relationship(  # noqa: F821
        secondary=user_roles, back_populates="users", lazy="selectin", passive_deletes=True
    )
    profile: Mapped[UserProfile | None] = relationship(  # noqa: F821
        back_populates="user",
        uselist=False,
        lazy="selectin",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    signup_referral: Mapped[ReferralCode | None] = relationship(  # noqa: F821
        foreign_keys=[signup_referral_code_id],
        lazy="selectin",
    )

    def __str__(self) -> str:
        return f"{self.full_name} ({self.username})"


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
