from __future__ import annotations

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification, User
from app.schemas.notifications import NotificationListData, NotificationRead


def _serialize_notification(row: Notification) -> NotificationRead:
    return NotificationRead(
        id=row.id,
        kind=row.kind,
        title=row.title,
        message=row.message,
        link=row.link,
        is_read=row.is_read,
        read_at=row.read_at,
        created_at=row.created_at,
    )


def add_notification(
    db: AsyncSession,
    *,
    user_id: int,
    kind: str,
    title: str,
    message: str,
    link: str | None = None,
    actor_user_id: int | None = None,
) -> None:
    """Stage a notification row in the current DB transaction (skips self-actions)."""
    if actor_user_id is not None and actor_user_id == user_id:
        return
    db.add(
        Notification(
            user_id=user_id,
            actor_user_id=actor_user_id,
            kind=kind,
            title=title[:160],
            message=message,
            link=link[:255] if link else None,
        )
    )


async def list_my_notifications(
    db: AsyncSession, user: User, *, limit: int = 30
) -> NotificationListData:
    unread_count = int(
        (
            await db.scalar(
                select(func.count(Notification.id)).where(
                    Notification.user_id == user.id,
                    Notification.is_read.is_(False),
                )
            )
        )
        or 0
    )
    total = int(
        (
            await db.scalar(
                select(func.count(Notification.id)).where(Notification.user_id == user.id)
            )
        )
        or 0
    )
    rows = list(
        (
            await db.scalars(
                select(Notification)
                .where(Notification.user_id == user.id)
                .order_by(Notification.created_at.desc(), Notification.id.desc())
                .limit(limit)
            )
        ).all()
    )
    return NotificationListData(
        unread_count=unread_count,
        total=total,
        items=[_serialize_notification(r) for r in rows],
    )


async def mark_notification_read(
    db: AsyncSession, user: User, notification_id: int
) -> NotificationRead:
    row = await db.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == user.id,
        )
    )
    if row is None:
        raise HTTPException(404, "Notification not found")
    if not row.is_read:
        row.is_read = True
        row.read_at = datetime.now(UTC)
        await db.commit()
        await db.refresh(row)
    return _serialize_notification(row)


async def mark_all_notifications_read(db: AsyncSession, user: User) -> int:
    now = datetime.now(UTC)
    result = await db.execute(
        update(Notification)
        .where(
            Notification.user_id == user.id,
            Notification.is_read.is_(False),
        )
        .values(is_read=True, read_at=now)
    )
    await db.commit()
    return int(result.rowcount or 0)
