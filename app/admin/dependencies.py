import hmac
from collections.abc import AsyncIterator
from time import time
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import password_fingerprint
from app.models import (
    ContactRequest,
    ResourceStatus,
    StoreResource,
    Suggestion,
    User,
    WithdrawalRequest,
    WithdrawalStatus,
)
from app.permissions.policies import is_staff
from app.repositories.users import get_user
from app.services.email import EmailSender
from app.services.storage import FileStorage


async def get_admin_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.admin_session_factory() as db:
        yield db


AdminDB = Annotated[AsyncSession, Depends(get_admin_db)]


async def current_admin(request: Request, db: AdminDB) -> User:
    session = request.session
    issued = session.get("issued_at")
    user_id = session.get("admin_id")
    stamp = session.get("stamp")
    valid = (
        isinstance(issued, int)
        and 0 <= time() - issued < settings.ADMIN_SESSION_MAX_AGE
        and isinstance(user_id, int)
        and isinstance(stamp, str)
    )
    user = await get_user(db, user_id) if valid else None
    if (
        user is None
        or not is_staff(user)
        or not hmac.compare_digest(stamp, password_fingerprint(user.password))
    ):
        session.clear()
        raise HTTPException(303, headers={"Location": str(request.url_for("admin_login"))})
    # Keep the loaded authorization snapshot independent of form transaction
    # rollbacks; templates must never trigger implicit async database loads.
    db.expunge_all()
    request.state.admin_user = user
    request.state.unread_contact_count = int(
        (
            await db.scalar(
                select(func.count(ContactRequest.id)).where(ContactRequest.is_read.is_(False))
            )
        )
        or 0
    )
    request.state.pending_notes_count = int(
        (
            await db.scalar(
                select(func.count(StoreResource.id)).where(
                    StoreResource.status == ResourceStatus.IN_REVIEW.value,
                    StoreResource.is_active.is_(True),
                )
            )
        )
        or 0
    )
    request.state.pending_withdrawals_count = int(
        (
            await db.scalar(
                select(func.count(WithdrawalRequest.id)).where(
                    WithdrawalRequest.status == WithdrawalStatus.APPROVAL_PENDING.value
                )
            )
        )
        or 0
    )
    request.state.unread_suggestions_count = int(
        (
            await db.scalar(
                select(func.count(Suggestion.id)).where(Suggestion.is_read.is_(False))
            )
        )
        or 0
    )
    return user


CurrentAdmin = Annotated[User, Depends(current_admin)]


async def get_file_storage(request: Request) -> FileStorage:
    return request.app.state.file_storage


Storage = Annotated[FileStorage, Depends(get_file_storage)]


async def get_admin_email_sender(request: Request) -> EmailSender:
    return request.app.state.email_sender


AdminEmailSender = Annotated[EmailSender, Depends(get_admin_email_sender)]


def origin(url: str):
    try:
        value = urlsplit(url)
        if (
            value.scheme not in {"http", "https"}
            or not value.hostname
            or value.username
            or value.password
        ):
            return None
        return (
            value.scheme,
            value.hostname.lower(),
            value.port or (443 if value.scheme == "https" else 80),
        )
    except ValueError:
        return None


async def verify_csrf(request: Request):
    """Every admin mutation, including login/logout, needs its form's token."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    source = request.headers.get("origin") or request.headers.get("referer")
    if source and origin(source) != origin(str(request.url)):
        raise HTTPException(403, "Cross-site request rejected")
    form = await request.form()
    token, expected = form.get("csrf_token"), request.session.get("csrf_token")
    if (
        not isinstance(token, str)
        or not isinstance(expected, str)
        or not hmac.compare_digest(token, expected)
    ):
        raise HTTPException(403, "Your form session expired. Reload the page and try again.")
