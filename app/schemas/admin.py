from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.security import validate_password
from app.models import UserStatus
from app.schemas.auth import ProfileInput


class AdminUserInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1, max_length=150)
    username: str = Field(min_length=3, max_length=30, pattern=r"^[a-z0-9_]+$")
    email: EmailStr = Field(max_length=255)
    phone_no: str | None = Field(default=None, max_length=20)
    password: str | None = None
    status: UserStatus = UserStatus.ACTIVE
    is_active: bool = True
    role_ids: list[int] = Field(min_length=1)

    @field_validator("full_name", "username", "email", mode="before")
    @classmethod
    def normalize(cls, value, info):
        if isinstance(value, str):
            value = value.strip()
            return value.lower() if info.field_name != "full_name" else value
        return value

    @field_validator("password")
    @classmethod
    def check_password(cls, value):
        return validate_password(value) if value else None


class RoleInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    display_name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=255)
    is_default: bool = False
    is_active: bool = True
    permission_ids: list[int] = Field(default_factory=list)


class PermissionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=3, max_length=100, pattern=r"^[a-z][a-z0-9_]*:[a-z][a-z0-9_]*$")
    display_name: str = Field(min_length=1, max_length=150)
    module: str = Field(min_length=1, max_length=50)


class AdminProfileInput(ProfileInput):
    has_store: bool = False
    store_name: str | None = Field(default=None, max_length=150)
    store_slug: str | None = Field(default=None, max_length=60, pattern=r"^[a-z0-9_-]+$")
    store_tagline: str | None = Field(default=None, max_length=200)
    store_bio: str | None = Field(default=None, max_length=10000)
    focus_courses: str | None = Field(default=None, max_length=255)
    is_store_verified: bool = False

    payout_method: Literal["bKash", "Nagad", "Bank Account"] | None = None
    payout_wallet: str | None = Field(default=None, max_length=30)
    bank_account_name: str | None = Field(default=None, max_length=150)
    bank_account_number: str | None = Field(default=None, max_length=60)
    bank_name: str | None = Field(default=None, max_length=120)
    bank_district: str | None = Field(default=None, max_length=100)
    bank_branch: str | None = Field(default=None, max_length=120)
    bank_phone: str | None = Field(default=None, max_length=30)

    address: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=100)
    website_url: str | None = Field(default=None, max_length=255)
    facebook_url: str | None = Field(default=None, max_length=255)
    linkedin_url: str | None = Field(default=None, max_length=255)

    @field_validator("store_slug", mode="before")
    @classmethod
    def normalize_store_slug(cls, value):
        if isinstance(value, str):
            cleaned = value.strip().lower()
            return cleaned or None
        return value
