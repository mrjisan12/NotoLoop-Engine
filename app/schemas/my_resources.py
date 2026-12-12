from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class MyResourceRead(BaseModel):
    id: int
    slug: str
    title: str
    description: str | None = None
    course_code: str | None = None
    course_name: str | None = None
    department: str | None = None
    university: str | None = None
    level: str | None = None
    subject: str | None = None
    doc_type: str
    price: int
    original_price: int | None = None
    page_count: int | None = None
    format: str = "PDF"
    language: str = "English"
    semester: str | None = None
    whats_included: list[str] = Field(default_factory=list)
    status: str
    status_label: str
    moderation_score: int
    moderation_stage: str
    rejection_reason: str | None = None
    sales_count: int = 0
    earnings: int = 0
    downloads_count: int = 0
    rating: float = 0.0
    review_count: int = 0
    file_original_name: str | None = None
    file_size_bytes: int | None = None
    thumbnail_url: str | None = None
    submitted_at: datetime | None = None
    moderated_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class MyResourceSummaryRead(BaseModel):
    total_uploads: int = 0
    published_count: int = 0
    in_review_count: int = 0
    draft_count: int = 0
    unlisted_count: int = 0
    rejected_count: int = 0
    total_sales: int = 0
    total_earnings: int = 0


class MyResourceListData(BaseModel):
    summary: MyResourceSummaryRead
    total: int
    page: int
    limit: int
    total_pages: int
    items: list[MyResourceRead]


class MyResourceCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=220)
    course_code: str | None = Field(default=None, max_length=40)
    course_name: str | None = Field(default=None, max_length=150)
    department: str | None = Field(default=None, max_length=150)
    description: str | None = Field(default=None, max_length=5000)
    university: str | None = Field(default=None, max_length=120)
    level: str | None = Field(default=None, max_length=60)
    subject: str | None = Field(default=None, max_length=120)
    doc_type: str = Field(min_length=1, max_length=100)
    price: int = Field(default=0, ge=0, le=50000)
    original_price: int | None = Field(default=None, ge=0, le=50000)
    page_count: int | None = Field(default=None, ge=1, le=5000)
    semester: str | None = Field(default=None, max_length=60)
    language: str = Field(default="English", min_length=2, max_length=40)
    whats_included: list[str] | str | None = None
    status: Literal["draft", "in_review"] = "in_review"

    @field_validator("status", mode="before")
    @classmethod
    def normalize_initial_status(cls, value):
        if isinstance(value, str):
            normalized = value.strip().lower().replace(" ", "_")
            return normalized
        return value

    @model_validator(mode="after")
    def validate_prices(self):
        if self.original_price is not None and self.original_price < self.price:
            raise ValueError("original_price cannot be less than price")
        return self


class MyResourceUpdateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=3, max_length=220)
    course_code: str | None = Field(default=None, max_length=40)
    course_name: str | None = Field(default=None, max_length=150)
    department: str | None = Field(default=None, max_length=150)
    description: str | None = Field(default=None, max_length=5000)
    university: str | None = Field(default=None, max_length=120)
    level: str | None = Field(default=None, max_length=60)
    subject: str | None = Field(default=None, max_length=120)
    doc_type: str | None = Field(default=None, min_length=1, max_length=100)
    price: int | None = Field(default=None, ge=0, le=50000)
    original_price: int | None = Field(default=None, ge=0, le=50000)
    page_count: int | None = Field(default=None, ge=1, le=5000)
    semester: str | None = Field(default=None, max_length=60)
    language: str | None = Field(default=None, min_length=2, max_length=40)
    whats_included: list[str] | str | None = None
    status: str | None = Field(default=None, max_length=30)

    @field_validator("status", mode="before")
    @classmethod
    def normalize_status(cls, value):
        if isinstance(value, str):
            cleaned = value.strip().lower().replace(" ", "_")
            return cleaned or None
        return value


class MyResourceDeleteRead(BaseModel):
    resource_id: int
    slug: str
    deletion_mode: Literal["deleted", "soft_deleted"]


class MyResourceDownloadRead(BaseModel):
    resource_id: int
    slug: str
    filename: str
    download_url: str
    expires_in: int = 300


class AdminLoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    identifier: str = Field(min_length=2, max_length=255)
    password: str = Field(min_length=1, max_length=256)


class AdminStaffSummaryRead(BaseModel):
    id: int
    full_name: str
    username: str
    email: str
    roles: list[str] = Field(default_factory=list)


class AdminLoginRead(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    admin: AdminStaffSummaryRead


class ModerationQueueSellerRead(BaseModel):
    id: int
    full_name: str
    username: str
    email: str
    store_name: str | None = None
    university: str | None = None
    is_verified: bool
    is_profile_approved: bool


class ModerationQueueItemRead(MyResourceRead):
    seller: ModerationQueueSellerRead
    review_download_url: str | None = None


class ModerationQueueListData(BaseModel):
    status_filter: str
    total: int
    page: int
    limit: int
    total_pages: int
    items: list[ModerationQueueItemRead]


class ModerationDecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["approve", "reject"]
    target_status: Literal["published", "unlisted"] = "published"
    reason: str | None = Field(default=None, max_length=1500)

    @model_validator(mode="before")
    @classmethod
    def normalize_aliases(cls, data):
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        if "rejection_reason" in normalized and "reason" not in normalized:
            normalized["reason"] = normalized.pop("rejection_reason")
        raw_dec = normalized.get("decision")
        if isinstance(raw_dec, str):
            dec = raw_dec.strip().lower().replace(" ", "_")
            if dec in {"approve", "approved", "publish", "published"}:
                normalized["decision"] = "approve"
                if dec in {"published", "unlisted"} and "target_status" not in normalized:
                    normalized["target_status"] = dec
            elif dec == "unlisted":
                normalized["decision"] = "approve"
                normalized.setdefault("target_status", "unlisted")
            elif dec in {"reject", "rejected"}:
                normalized["decision"] = "reject"
        raw_target = normalized.get("target_status")
        if isinstance(raw_target, str):
            normalized["target_status"] = raw_target.strip().lower()
        return normalized

    @model_validator(mode="after")
    def require_reason_on_reject(self):
        if self.decision == "reject":
            if not self.reason or len(self.reason.strip()) < 5:
                raise ValueError("Provide a clear rejection reason (at least 5 characters).")
        return self


class ModerationDecisionRead(BaseModel):
    resource_id: int
    slug: str
    previous_status: str
    status: str
    status_label: str
    moderation_score: int
    rejection_reason: str | None = None
    moderated_at: datetime
    moderated_by_user_id: int
