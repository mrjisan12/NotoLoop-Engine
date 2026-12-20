from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SuggestionCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: int = Field(ge=1, le=5)
    description: str = Field(min_length=2, max_length=2000)

    @field_validator("description", mode="before")
    @classmethod
    def clean_description(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip()
        return value


class SuggestionRead(BaseModel):
    id: int
    user_id: int | None = None
    user_name: str | None = None
    user_email: str | None = None
    rating: int
    description: str
    created_at: datetime
