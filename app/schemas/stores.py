from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


class StoreCardRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    store_slug: str
    store_name: str
    tagline: str | None = None
    bio: str | None = None
    avatar_url: str | None = None
    banner_url: str | None = None
    is_verified: bool
    study_level: str | None = None
    university: str | None = None
    institution_short_name: str | None = None
    department: str | None = None
    year_level: str | None = None
    rating: float = 0.0
    review_count: int = 0
    sales_count: int = 0
    resources_count: int = 0
    followers_count: int = 0


class PopularStoresListData(BaseModel):
    total: int
    items: list[StoreCardRead]


class AllStoresListData(BaseModel):
    total: int
    page: int
    limit: int
    pages: int
    items: list[StoreCardRead]


class StoreProfilePublicRead(StoreCardRead):
    owner_name: str
    focus_courses: list[str] = Field(default_factory=list)
    is_following: bool = False
    doc_type_counts: dict[str, int] = Field(default_factory=dict)
    joined_at: datetime


class StoreResourceRead(BaseModel):
    id: int
    slug: str
    title: str
    course_code: str | None = None
    course_name: str | None = None
    department: str | None = None
    doc_type: str
    description: str | None = None
    price: int
    original_price: int | None = None
    page_count: int | None = None
    thumbnail_url: str | None = None
    sales_count: int = 0
    downloads_count: int = 0
    rating: float = 0.0
    review_count: int = 0
    created_at: datetime


class StoreResourceListData(BaseModel):
    store_username: str
    doc_type: str | None = None
    total: int
    page: int
    limit: int
    total_pages: int
    items: list[StoreResourceRead]


class StoreReviewRead(BaseModel):
    id: int
    reviewer_user_id: int | None = None
    reviewer_name: str
    reviewer_avatar_url: str | None = None
    reviewer_institution: str | None = None
    resource_id: int | None = None
    resource_title: str | None = None
    rating: int
    comment: str
    is_verified_purchase: bool = True
    created_at: datetime


class StoreReviewsSummaryRead(BaseModel):
    average_rating: float = 0.0
    total_reviews: int = 0
    positive_percentage: int = 0
    rating_breakdown: dict[int, int] = Field(default_factory=dict)


class StoreReviewListData(BaseModel):
    store_username: str
    summary: StoreReviewsSummaryRead
    total: int
    page: int
    limit: int
    total_pages: int
    items: list[StoreReviewRead]


class StoreReviewCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    rating: int = Field(ge=1, le=5)
    comment: str = Field(min_length=5, max_length=2000)


class StoreReviewUpdateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    rating: int | None = Field(default=None, ge=1, le=5)
    comment: str | None = Field(default=None, min_length=5, max_length=2000)


class StoreReviewMutationResponseRead(BaseModel):
    store_username: str
    summary: StoreReviewsSummaryRead
    review: StoreReviewRead


class StoreFollowStateRead(BaseModel):
    store_username: str
    is_following: bool
    followers_count: int


class StoreMessageCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    sender_name: str | None = Field(default=None, min_length=2, max_length=150)
    sender_email: EmailStr | None = Field(default=None, max_length=255)
    subject: str | None = Field(default=None, max_length=200)
    message: str = Field(min_length=5, max_length=3000)

    @model_validator(mode="before")
    @classmethod
    def normalize_aliases(cls, data):
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        if "name" in payload and "sender_name" not in payload:
            payload["sender_name"] = payload.pop("name")
        if "email" in payload and "sender_email" not in payload:
            payload["sender_email"] = payload.pop("email")
        if "body" in payload and "message" not in payload:
            payload["message"] = payload.pop("body")
        elif "content" in payload and "message" not in payload:
            payload["message"] = payload.pop("content")
        return payload

    @field_validator("sender_email", mode="after")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        return str(value).lower() if value else value


class StoreMessageRead(BaseModel):
    id: int
    store_username: str
    store_name: str
    sender_name: str
    sender_email: str
    subject: str | None = None
    message: str
    created_at: datetime
