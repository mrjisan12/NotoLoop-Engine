from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class EpsPaymentInitInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    resource_slug: str = Field(min_length=1, max_length=160)


class EpsPaymentInitRead(BaseModel):
    payment_id: int | None = None
    merchant_transaction_id: str
    customer_order_id: str
    eps_transaction_id: str | None = None
    redirect_url: str | None = None
    amount: int
    currency: str = "BDT"
    status: str
    is_free_unlock: bool = False
    resource_slug: str
    resource_title: str


class EpsPaymentVerifyRead(BaseModel):
    payment_id: int
    merchant_transaction_id: str
    customer_order_id: str
    eps_transaction_id: str | None = None
    status: str
    amount: int
    currency: str = "BDT"
    financial_entity: str | None = None
    transaction_type: str | None = None
    eps_transaction_date: str | None = None
    error_message: str | None = None
    resource_slug: str
    resource_title: str
    unlocked: bool = False
    verified_at: datetime | None = None


class PaymentHistoryItemRead(BaseModel):
    id: int
    merchant_transaction_id: str
    customer_order_id: str
    eps_transaction_id: str | None = None
    gateway: str
    amount: int
    currency: str
    status: str
    financial_entity: str | None = None
    transaction_type: str | None = None
    eps_transaction_date: str | None = None
    error_message: str | None = None
    resource_id: int
    resource_slug: str
    resource_title: str
    verified_at: datetime | None = None
    created_at: datetime


class PaymentHistoryListData(BaseModel):
    total: int
    items: list[PaymentHistoryItemRead]
