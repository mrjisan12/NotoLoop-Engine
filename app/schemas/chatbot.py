from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ChatbotAskInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=600)

    @field_validator("message", mode="before")
    @classmethod
    def clean_message(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip()
        return value


class ChatbotLinkRead(BaseModel):
    label: str
    href: str


class ChatbotAskRead(BaseModel):
    reply: str
    matched_code: str | None = None
    category: str | None = None
    confidence: float = 0.0
    links: list[ChatbotLinkRead] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)
