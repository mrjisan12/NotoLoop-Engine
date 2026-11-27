from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.security import validate_password
from app.models import UserStatus


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    study_level_id: int | None = Field(default=None, gt=0)
    study_level: Literal["undergraduate", "postgraduate", "high_school", "other"] | None = Field(
        default=None, deprecated=True, description="Legacy value; use study_level_id instead."
    )
    university_id: int | None = Field(default=None, gt=0)
    subject_id: int | None = Field(default=None, gt=0)
    academic_year: str | None = Field(default=None, max_length=50)
    bio: str | None = Field(default=None, max_length=10000)


class SignupInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1, max_length=150)
    username: str = Field(min_length=3, max_length=30, pattern=r"^[a-zA-Z0-9_]+$")
    email: EmailStr = Field(max_length=255)
    phone_no: str | None = Field(default=None, max_length=20)
    password: str = Field(min_length=8, max_length=72)
    referred_by_code: str | None = Field(default=None, max_length=20)
    profile: ProfileInput | None = None

    @field_validator("full_name", "username", "email", mode="before")
    @classmethod
    def trim_identity(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("username", "email", mode="after")
    @classmethod
    def normalize_identity(cls, value: str) -> str:
        return value.lower()

    @field_validator("password", mode="before")
    @classmethod
    def check_password(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Password must be a string")
        return validate_password(value)


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    identifier: str = Field(min_length=1, max_length=255, description="Username or email")
    password: str = Field(min_length=1, max_length=72)


class ProfileRead(ProfileInput):
    model_config = ConfigDict(from_attributes=True)

    study_level: str | None = None
    profile_photo: str | None = None
    id: int
    user_id: int


class UserRead(BaseModel):
    id: int
    full_name: str
    username: str
    email: EmailStr
    phone_no: str | None
    status: UserStatus
    is_active: bool
    referral_code: str | None
    referred_by_user_id: int | None
    email_verified_at: datetime | None
    created_at: datetime
    updated_at: datetime
    roles: list[str]
    profile: ProfileRead | None


class LoginRead(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserRead
