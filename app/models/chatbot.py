from __future__ import annotations

from sqlalchemy import Boolean, Integer, String, Text, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import BIGINT, Base, TimestampMixin


class ChatbotFaq(TimestampMixin, Base):
    """Admin-managed and seeded FAQ knowledge base entries for the NotoLoop chatbot."""

    __tablename__ = "chatbot_faqs"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    code: Mapped[str | None] = mapped_column(String(40), unique=True, index=True)
    category: Mapped[str] = mapped_column(String(120), index=True)
    question: Mapped[str] = mapped_column(String(500))
    answer: Mapped[str] = mapped_column(Text)
    keywords: Mapped[str | None] = mapped_column(Text)
    action_label: Mapped[str | None] = mapped_column(String(80))
    action_url: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    def __str__(self) -> str:
        return f"{self.code or self.id}: {self.question}"
