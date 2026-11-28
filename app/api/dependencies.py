import hmac
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.services.email import EmailSender
from app.services.storage import FileStorage

api_token_header = APIKeyHeader(
    name="X-API-Token",
    auto_error=False,
    description="Shared platform API token configured via API_TOKEN.",
)


async def verify_api_token(
    request: Request,
    header_token: Annotated[str | None, Depends(api_token_header)],
) -> None:
    """Require the configured API_TOKEN on every /api/v1 request."""
    token = (
        header_token
        or request.headers.get("api-token")
        or request.headers.get("api_token")
        or ""
    )
    expected = settings.API_TOKEN.get_secret_value()
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(401, "Invalid or missing API token")


async def get_db() -> AsyncIterator[AsyncSession]:
    """One session per request; close it and roll back uncommitted work on exit."""
    async with AsyncSessionLocal() as db:
        yield db


async def get_api_storage(request: Request) -> FileStorage:
    return request.app.state.file_storage


async def get_email_sender(request: Request) -> EmailSender:
    return request.app.state.email_sender


# Add `db: DBSession` to an async route to use the database.
DBSession = Annotated[AsyncSession, Depends(get_db)]
ApiStorage = Annotated[FileStorage, Depends(get_api_storage)]
EmailService = Annotated[EmailSender, Depends(get_email_sender)]
