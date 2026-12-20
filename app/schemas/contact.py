from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class ContactCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=150)
    email: EmailStr = Field(max_length=255)
    query: str = Field(min_length=5, max_length=3000)

    @field_validator("name", "query", mode="before")
    @classmethod
    def clean_text(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip().lower()
        return value


class ContactRead(BaseModel):
    id: int
    name: str
    email: str
    query: str
    is_read: bool
    created_at: datetime
