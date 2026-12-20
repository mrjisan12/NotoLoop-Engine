from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, false, func, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import BIGINT, Base, TimestampMixin


class BlogPost(TimestampMixin, Base):
    """Student-authored or platform academic blog articles."""

    __tablename__ = "blog_posts"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    author_user_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    slug: Mapped[str] = mapped_column(String(220), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(220))
    excerpt: Mapped[str] = mapped_column(String(500))
    content: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(80), default="Study Tips", server_default="Study Tips")
    tags: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    cover_image_key: Mapped[str | None] = mapped_column(String(500))
    read_time: Mapped[str] = mapped_column(String(40), default="3 min read", server_default="3 min read")
    is_published: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), index=True)
    is_featured: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    author: Mapped[User] = relationship(lazy="raise")  # noqa: F821

    def __str__(self) -> str:
        return self.title
