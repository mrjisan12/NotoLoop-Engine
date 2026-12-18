from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ResourceSellerSummaryRead(BaseModel):
    id: int
    username: str
    store_slug: str
    store_name: str
    avatar_url: str | None = None
    university: str | None = None
    is_verified: bool = False
    rating: float = 0.0
    sales_count: int = 0


class ResourceCatalogItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    title: str
    description: str | None = None
    university: str | None = None
    institution_name: str | None = None
    course_code: str | None = None
    course_name: str | None = None
    department: str | None = None
    level: str | None = None
    level_code: str | None = None
    subject: str | None = None
    doc_type: str
    price: int
    original_price: int | None = None
    rating: float = 0.0
    review_count: int = 0
    sales_count: int = 0
    downloads_count: int = 0
    page_count: int | None = None
    format: str = "PDF"
    language: str = "English"
    semester: str | None = None
    thumbnail_url: str | None = None
    is_trending: bool = False
    is_featured: bool = False
    seller: ResourceSellerSummaryRead
    created_at: datetime
    updated_at: datetime


class ResourceCatalogListData(BaseModel):
    total: int
    page: int
    limit: int
    total_pages: int
    items: list[ResourceCatalogItemRead]


class TrendingResourcesData(BaseModel):
    total: int
    items: list[ResourceCatalogItemRead]


class FilterFacetCountRead(BaseModel):
    value: str
    label: str
    short_name: str | None = None
    count: int = 0


class PriceRangeRead(BaseModel):
    min: int = 0
    max: int = 0


class ResourceFiltersData(BaseModel):
    total_resources: int = 0
    price_range: PriceRangeRead = Field(default_factory=PriceRangeRead)
    universities: list[FilterFacetCountRead] = Field(default_factory=list)
    levels: list[FilterFacetCountRead] = Field(default_factory=list)
    subjects: list[FilterFacetCountRead] = Field(default_factory=list)
    doc_types: list[FilterFacetCountRead] = Field(default_factory=list)


class ResourceReviewRead(BaseModel):
    id: int
    reviewer_user_id: int | None = None
    reviewer_name: str
    reviewer_avatar_url: str | None = None
    reviewer_institution: str | None = None
    rating: int
    comment: str
    is_verified_purchase: bool = True
    created_at: datetime


class ResourceDetailRead(ResourceCatalogItemRead):
    whats_included: list[str] = Field(default_factory=list)
    preview_pages: list[str] = Field(default_factory=list)
    is_purchased: bool = False
    has_reviewed: bool = False
    reviews: list[ResourceReviewRead] = Field(default_factory=list)
    related_resources: list[ResourceCatalogItemRead] = Field(default_factory=list)


class ResourcePreviewPageRead(BaseModel):
    page_number: int
    image_url: str
    is_watermarked: bool = True


class ResourcePreviewRead(BaseModel):
    resource_id: int
    slug: str
    title: str
    course_code: str | None = None
    university: str | None = None
    total_pages: int | None = None
    preview_count: int = 0
    watermark_text: str
    pages: list[ResourcePreviewPageRead] = Field(default_factory=list)


class ResourceReviewCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    rating: int = Field(ge=1, le=5)
    comment: str = Field(min_length=4, max_length=2000)


class ResourceReviewUpdateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    rating: int | None = Field(default=None, ge=1, le=5)
    comment: str | None = Field(default=None, min_length=4, max_length=2000)


class ResourceReviewDeleteRead(BaseModel):
    resource_slug: str
    review_id: int
    rating_avg: float = 0.0
    reviews_count: int = 0


class ResourceReviewCreateResponseRead(BaseModel):
    resource_slug: str
    rating_avg: float
    reviews_count: int
    review: ResourceReviewRead
