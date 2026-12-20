from __future__ import annotations

from sqlalchemy import Boolean, String, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import BIGINT, Base, TimestampMixin


class PromoPopup(TimestampMixin, Base):
    """Admin-managed promotional popup banner displayed on the landing page."""

    __tablename__ = "promo_popups"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200))
    link: Mapped[str | None] = mapped_column(String(500))
    image: Mapped[str] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), index=True)

    def __str__(self) -> str:
        return self.title
