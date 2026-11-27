from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import AsyncSessionLocal


async def get_db() -> AsyncIterator[AsyncSession]:
    """One session per request; close it and roll back uncommitted work on exit."""
    async with AsyncSessionLocal() as db:
        yield db


# Add `db: DBSession` to an async route to use the database.
DBSession = Annotated[AsyncSession, Depends(get_db)]
