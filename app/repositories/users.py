from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Role, User


def user_query():
    """Load the relationships needed by account policies and profile views."""
    return select(User).options(
        selectinload(User.roles).selectinload(Role.permissions), selectinload(User.profile)
    )


async def get_user(db: AsyncSession, user_id: int) -> User | None:
    return await db.scalar(user_query().where(User.id == user_id))
