from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DashboardOverviewRead(BaseModel):
    wallet_balance: int = 0
    total_sales_count: int = 0
    total_earnings: int = 0
    published_notes_count: int = 0
    total_notes_count: int = 0
    followers_count: int = 0
    average_rating: float = 0.0
    reviews_count: int = 0
    purchased_notes_count: int = 0
    pending_withdrawals_amount: int = 0
    profile_completion_percentage: int = 0
    is_profile_approved: bool = False
    has_store: bool = False
    is_store_published: bool = True


class PurchasedLibraryItemRead(BaseModel):
    purchase_id: int
    resource_id: int
    slug: str
    title: str
    course_code: str | None = None
    doc_type: str
    page_count: int | None = None
    thumbnail_url: str | None = None
    seller_name: str
    seller_store_slug: str | None = None
    amount_paid: int
    purchased_at: datetime
    download_url: str


class PurchasedLibraryListData(BaseModel):
    total: int
    items: list[PurchasedLibraryItemRead]


class NoteAnalyticsItemRead(BaseModel):
    resource_id: int
    slug: str
    title: str
    course_code: str | None = None
    status: str
    price: int
    sales_count: int
    downloads_count: int
    earnings: int
    rating_avg: float
    reviews_count: int


class AnalyticsSummaryRead(BaseModel):
    total_sales_count: int = 0
    total_downloads_count: int = 0
    total_earnings: int = 0
    average_rating: float = 0.0
    notes: list[NoteAnalyticsItemRead] = Field(default_factory=list)


class TransactionItemRead(BaseModel):
    id: str
    kind: str  # "sale" | "purchase" | "withdrawal" | "payment_attempt"
    title: str
    amount: int
    direction: str  # "credit" | "debit"
    status: str
    reference_code: str | None = None
    payment_method: str | None = None
    counterparty: str | None = None
    resource_slug: str | None = None
    created_at: datetime


class TransactionHistoryData(BaseModel):
    account_balance: int = 0
    total: int = 0
    items: list[TransactionItemRead] = Field(default_factory=list)


class WithdrawalCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: int = Field(ge=100, description="Minimum withdrawal amount is BDT 100")
    policy_acknowledged: bool
    student_note: str | None = Field(default=None, max_length=1000)


class WithdrawalRead(BaseModel):
    id: int
    reference_code: str
    amount: int
    payout_method: str
    payout_account: str
    status: str
    proof_image_url: str | None = None
    student_note: str | None = None
    admin_note: str | None = None
    created_at: datetime
    updated_at: datetime


class WithdrawalListData(BaseModel):
    account_balance: int = 0
    minimum_withdrawal_amount: int = 100
    total: int = 0
    items: list[WithdrawalRead] = Field(default_factory=list)
