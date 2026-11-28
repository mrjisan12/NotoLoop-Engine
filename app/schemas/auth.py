from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.security import validate_password
from app.models import UserStatus


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    study_level_id: int | None = Field(default=None, gt=0)
    study_level: str | None = Field(
        default=None,
        max_length=30,
        description="Study level code (e.g. university, olevel, alevel, college, school).",
    )
    institution_id: int | None = Field(default=None, gt=0)
    institution_slug: str | None = Field(
        default=None,
        max_length=80,
        description="Institution slug (e.g. nsu, brac, mastermind_o).",
    )
    subject_id: int | None = Field(default=None, gt=0)
    academic_year: str | None = Field(default=None, max_length=50)
    bio: str | None = Field(default=None, max_length=10000)

    @field_validator("study_level", "institution_slug", mode="before")
    @classmethod
    def normalize_code(cls, value):
        if isinstance(value, str):
            cleaned = value.strip().lower()
            return cleaned or None
        return value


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


class ProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    study_level_id: int | None = None
    study_level: str | None = None
    institution_id: int | None = None
    institution_slug: str | None = None
    institution_name: str | None = None
    subject_id: int | None = None
    profile_photo: str | None = None
    academic_year: str | None = None
    bio: str | None = None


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
