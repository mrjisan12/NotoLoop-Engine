from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PromoPopupInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=2, max_length=200)
    link: str | None = Field(default=None, max_length=500)
    is_active: bool = True

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("link", mode="before")
    @classmethod
    def clean_link(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                return None
            if not (
                cleaned.startswith("/")
                or cleaned.startswith("http://")
                or cleaned.startswith("https://")
            ):
                raise ValueError("Link must start with '/', 'http://', or 'https://'.")
            return cleaned
        return value


class PromoPopupRead(BaseModel):
    id: int
    title: str
    link: str | None = None
    image_url: str
    is_active: bool
    updated_at: datetime
