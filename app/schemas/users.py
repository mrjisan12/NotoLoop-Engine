from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.auth import ProfileCompletionRead, ProfileRead, UserRead


class StudentProfileUpdateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    full_name: str | None = Field(default=None, min_length=1, max_length=150)
    phone_no: str | None = Field(default=None, max_length=20)
    study_level_id: int | None = Field(default=None, gt=0)
    study_level: str | None = Field(default=None, max_length=30)
    institution_id: int | None = Field(default=None, gt=0)
    institution_slug: str | None = Field(default=None, max_length=80)
    department: str | None = Field(default=None, max_length=150)
    academic_year: str | None = Field(default=None, max_length=50)
    bio: str | None = Field(default=None, max_length=10000)
    city: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=255)
    website_url: str | None = Field(default=None, max_length=255)
    facebook_url: str | None = Field(default=None, max_length=255)
    linkedin_url: str | None = Field(default=None, max_length=255)

    @model_validator(mode="before")
    @classmethod
    def normalize_aliases(cls, data):
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        if "name" in payload and "full_name" not in payload:
            payload["full_name"] = payload.pop("name")
        if "phone" in payload and "phone_no" not in payload:
            payload["phone_no"] = payload.pop("phone")
        if "year" in payload and "academic_year" not in payload:
            payload["academic_year"] = payload.pop("year")
        if "university" in payload and "institution_slug" not in payload and "institution_id" not in payload:
            uni = payload.pop("university")
            if isinstance(uni, int) or (isinstance(uni, str) and uni.isdigit()):
                payload["institution_id"] = int(uni)
            elif isinstance(uni, str):
                payload["institution_slug"] = uni
        return payload

    @field_validator("study_level", "institution_slug", mode="before")
    @classmethod
    def normalize_codes(cls, value):
        if isinstance(value, str):
            cleaned = value.strip().lower()
            return cleaned or None
        return value


class PayoutUpdateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    payout_method: Literal["bKash", "Nagad", "Bank Account"]
    payout_wallet: str | None = Field(default=None, max_length=30)
    bank_account_name: str | None = Field(default=None, max_length=150)
    bank_account_number: str | None = Field(default=None, max_length=60)
    bank_name: str | None = Field(default=None, max_length=120)
    bank_district: str | None = Field(default=None, max_length=100)
    bank_branch: str | None = Field(default=None, max_length=120)
    bank_phone: str | None = Field(default=None, max_length=30)

    @model_validator(mode="after")
    def validate_method_fields(self):
        if self.payout_method in {"bKash", "Nagad"}:
            digits = "".join(ch for ch in (self.payout_wallet or "") if ch.isdigit())
            if len(digits) < 11:
                raise ValueError(f"{self.payout_method} requires a valid 11-digit mobile number")
        elif self.payout_method == "Bank Account":
            missing = [
                field
                for field in ("bank_account_name", "bank_account_number", "bank_name", "bank_branch")
                if not getattr(self, field)
            ]
            if missing:
                raise ValueError(
                    f"Bank Account requires: {', '.join(missing)}"
                )
        return self


class StoreSetupInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    store_name: str = Field(min_length=2, max_length=150)
    username: str | None = Field(
        default=None, min_length=3, max_length=30, pattern=r"^[a-zA-Z0-9_-]+$"
    )
    store_tagline: str | None = Field(default=None, max_length=200)
    bio: str | None = Field(default=None, max_length=10000)
    focus_courses: str | None = Field(default=None, max_length=255)
    is_store_published: bool | None = None
    # Optional inline payout fields (used by OpenStoreModal)
    payout_method: Literal["bKash", "Nagad", "Bank Account"] | None = None
    payout_wallet: str | None = Field(default=None, max_length=30)
    bank_account_name: str | None = Field(default=None, max_length=150)
    bank_account_number: str | None = Field(default=None, max_length=60)
    bank_name: str | None = Field(default=None, max_length=120)
    bank_district: str | None = Field(default=None, max_length=100)
    bank_branch: str | None = Field(default=None, max_length=120)
    bank_phone: str | None = Field(default=None, max_length=30)

    @model_validator(mode="before")
    @classmethod
    def normalize_aliases(cls, data):
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        if "store_slug" in payload and "username" not in payload:
            payload["username"] = payload.pop("store_slug")
        if "store_bio" in payload and "bio" not in payload:
            payload["bio"] = payload.pop("store_bio")
        if "tagline" in payload and "store_tagline" not in payload:
            payload["store_tagline"] = payload.pop("tagline")
        return payload

    @field_validator("username", mode="after")
    @classmethod
    def normalize_username(cls, value: str | None) -> str | None:
        return value.lower() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_optional_payout(self):
        if self.payout_method is not None:
            PayoutUpdateInput(
                payout_method=self.payout_method,
                payout_wallet=self.payout_wallet,
                bank_account_name=self.bank_account_name,
                bank_account_number=self.bank_account_number,
                bank_name=self.bank_name,
                bank_district=self.bank_district,
                bank_branch=self.bank_branch,
                bank_phone=self.bank_phone,
            )
        return self


class UsernameCheckRead(BaseModel):
    username: str
    available: bool
    reason: str | None = None


class ProfileMediaRead(BaseModel):
    key: str
    url: str | None = None
    profile: ProfileRead
    profile_completion: ProfileCompletionRead


class StudentProfileDetailRead(BaseModel):
    user: UserRead
    profile: ProfileRead | None
    profile_completion: ProfileCompletionRead


class StoreVisibilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_store_published: bool
