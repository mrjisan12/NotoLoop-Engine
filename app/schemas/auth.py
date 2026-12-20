from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.core.security import validate_password
from app.models import UserStatus, VerificationPurpose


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
    department: str | None = Field(default=None, max_length=150)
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
    username: str | None = Field(
        default=None, min_length=3, max_length=30, pattern=r"^[a-zA-Z0-9_]+$"
    )
    email: EmailStr = Field(max_length=255)
    phone_no: str | None = Field(default=None, max_length=20)
    password: str = Field(min_length=8, max_length=72)
    confirm_password: str = Field(min_length=8, max_length=72)
    referral_code: str | None = Field(default=None, max_length=40)
    study_level: str | None = Field(default=None, max_length=30)
    study_level_id: int | None = Field(default=None, gt=0)
    institution_id: int | None = Field(default=None, gt=0)
    institution_slug: str | None = Field(default=None, max_length=80)
    profile: ProfileInput | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_aliases(cls, data):
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        if "name" in payload and "full_name" not in payload:
            payload["full_name"] = payload.pop("name")
        if "referred_by_code" in payload and "referral_code" not in payload:
            payload["referral_code"] = payload.pop("referred_by_code")
        return payload

    @field_validator("full_name", "username", "email", "referral_code", mode="before")
    @classmethod
    def trim_identity(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("username", "email", "study_level", "institution_slug", mode="after")
    @classmethod
    def normalize_identity(cls, value: str | None) -> str | None:
        return value.lower() if isinstance(value, str) else value

    @field_validator("referral_code", mode="after")
    @classmethod
    def normalize_referral(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        return cleaned or None

    @field_validator("password", mode="before")
    @classmethod
    def check_password(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Password must be a string")
        return validate_password(value)

    @model_validator(mode="after")
    def merge_profile_and_check_passwords(self):
        if self.password != self.confirm_password:
            raise ValueError("password and confirm_password do not match")

        top_profile_fields = {
            "study_level": self.study_level,
            "study_level_id": self.study_level_id,
            "institution_id": self.institution_id,
            "institution_slug": self.institution_slug,
        }
        has_top_fields = any(v is not None for v in top_profile_fields.values())
        if has_top_fields:
            base = self.profile.model_dump() if self.profile else {}
            for key, val in top_profile_fields.items():
                if val is not None:
                    base[key] = val
            self.profile = ProfileInput(**base)

        return self


class VerifyOtpInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=255)
    otp: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


class ResendOtpInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=255)
    purpose: VerificationPurpose = VerificationPurpose.SIGNUP

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    identifier: str = Field(min_length=1, max_length=255, description="Username or email")
    password: str = Field(min_length=1, max_length=72)
    remember_me: bool = True

    @model_validator(mode="before")
    @classmethod
    def support_email_alias(cls, data):
        if isinstance(data, dict) and "email" in data and "identifier" not in data:
            copied = dict(data)
            copied["identifier"] = copied.pop("email")
            return copied
        return data


class RefreshTokenInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str | None = Field(default=None, min_length=10, max_length=255)


class LogoutInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str | None = Field(default=None, min_length=10, max_length=255)


class ForgotPasswordInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=255)

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


class ResetPasswordInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=255)
    otp: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")
    new_password: str = Field(min_length=8, max_length=72)
    confirm_password: str = Field(min_length=8, max_length=72)

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, value):
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("new_password", mode="before")
    @classmethod
    def check_new_password(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Password must be a string")
        return validate_password(value)

    @model_validator(mode="after")
    def check_passwords_match(self):
        if self.new_password != self.confirm_password:
            raise ValueError("new_password and confirm_password do not match")
        return self


class ChangePasswordInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=72)
    new_password: str = Field(min_length=8, max_length=72)
    confirm_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password", mode="before")
    @classmethod
    def check_new_password(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Password must be a string")
        return validate_password(value)

    @model_validator(mode="after")
    def check_passwords(self):
        if self.new_password != self.confirm_password:
            raise ValueError("New password and confirm password do not match.")
        if self.new_password == self.current_password:
            raise ValueError("New password must be different from your current password.")
        return self


class ProfileChecklistItemRead(BaseModel):
    id: str
    title: str
    description: str
    weight: int
    completed: bool
    badge_text: str


class ProfileCompletionRead(BaseModel):
    percentage: int
    is_complete: bool
    is_profile_approved: bool
    is_store_public: bool
    status: str
    approval_status: str
    completed_count: int
    total_count: int
    items: list[ProfileChecklistItemRead]


class ProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    study_level_id: int | None = None
    study_level: str | None = None
    institution_id: int | None = None
    institution_slug: str | None = None
    institution_name: str | None = None
    department: str | None = None
    academic_year: str | None = None
    profile_photo: str | None = None
    avatar_url: str | None = None
    bio: str | None = None
    has_store: bool = False
    store_name: str | None = None
    store_slug: str | None = None
    store_tagline: str | None = None
    store_bio: str | None = None
    store_banner: str | None = None
    store_banner_url: str | None = None
    focus_courses: str | None = None
    is_store_verified: bool = False
    is_store_published: bool = True
    payout_method: str | None = None
    payout_wallet: str | None = None
    bank_account_name: str | None = None
    bank_account_number: str | None = None
    bank_name: str | None = None
    bank_district: str | None = None
    bank_branch: str | None = None
    bank_phone: str | None = None
    wallet_balance: int = 0
    address: str | None = None
    city: str | None = None
    website_url: str | None = None
    facebook_url: str | None = None
    linkedin_url: str | None = None


class UserRead(BaseModel):
    id: int
    full_name: str
    username: str
    email: EmailStr
    phone_no: str | None
    status: UserStatus
    is_active: bool
    is_verified: bool
    is_profile_approved: bool
    profile_approval_status: str
    profile_rejection_reason: str | None = None
    referral_code: str | None
    referred_by_user_id: int | None
    signup_referral_code_id: int | None = None
    signup_fee_amount: int = 0
    registration_payment_status: str = "free"
    registration_payment_reference: str | None = None
    approval_email_sent_at: datetime | None = None
    email_verified_at: datetime | None
    last_login_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    roles: list[str]
    profile: ProfileRead | None
    profile_completion: ProfileCompletionRead | None = None


class SignupRead(BaseModel):
    email: EmailStr
    otp_expires_in: int
    resend_cooldown_seconds: int
    referral_bonus_amount: int = 0
    payment_required: bool = False
    signup_fee_amount: int = 0
    registration_payment_status: str = "free"
    user: UserRead


class VerifyOtpRead(BaseModel):
    access_token: str | None = None
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int = 0
    refresh_expires_in: int = 0
    payment_required: bool = False
    signup_fee_amount: int = 0
    registration_payment_status: str = "free"
    user: UserRead


class LoginRead(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_expires_in: int
    user: UserRead
