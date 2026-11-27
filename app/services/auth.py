import secrets

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import DUMMY_HASH, hash_password, verify_password
from app.models import Role, User, UserProfile
from app.permissions.policies import is_student
from app.repositories.users import get_user, user_query
from app.schemas.auth import ProfileRead, SignupInput, UserRead
from app.services.profiles import validated_profile_values


async def authenticate_credentials(db: AsyncSession, identifier: str, password: str) -> User | None:
    identifier = identifier.strip().lower()
    user = await db.scalar(
        user_query().where(or_(User.email == identifier, User.username == identifier))
    )
    valid = await verify_password(password, user.password if user else DUMMY_HASH)
    return user if user and valid else None


async def signup_student(db: AsyncSession, payload: SignupInput) -> User:
    role = await db.scalar(select(Role).where(Role.name == "student", Role.is_active.is_(True)))
    if role is None:
        raise HTTPException(503, "Student registration is unavailable. Run the initial seeder.")

    existing = await db.scalar(
        select(User.id).where(or_(User.email == payload.email, User.username == payload.username))
    )
    if existing:
        raise HTTPException(409, "Username or email is already registered")

    referred_by_id = None
    if payload.referred_by_code:
        referred_by_id = await db.scalar(
            select(User.id).where(User.referral_code == payload.referred_by_code)
        )
        if referred_by_id is None:
            raise HTTPException(400, "Invalid referral code")

    profile_values = await validated_profile_values(db, payload.profile) if payload.profile else {}
    user = User(
        full_name=payload.full_name,
        username=payload.username,
        email=str(payload.email),
        phone_no=payload.phone_no,
        password=await hash_password(payload.password),
        referral_code=secrets.token_hex(10),
        referred_by_user_id=referred_by_id,
        roles=[role],
        profile=UserProfile(**profile_values),
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Username or email is already registered") from None
    return await get_user(db, user.id)


async def login_student(db: AsyncSession, identifier: str, password: str) -> User:
    user = await authenticate_credentials(db, identifier, password)
    if user is None or not is_student(user):
        raise HTTPException(
            401,
            "Invalid credentials or account unavailable",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def public_user(user: User) -> UserRead:
    # Explicit output schema keeps password hashes and internal verification data private.
    return UserRead(
        id=user.id,
        full_name=user.full_name,
        username=user.username,
        email=user.email,
        phone_no=user.phone_no,
        status=user.status,
        is_active=user.is_active,
        referral_code=user.referral_code,
        referred_by_user_id=user.referred_by_user_id,
        email_verified_at=user.email_verified_at,
        created_at=user.created_at,
        updated_at=user.updated_at,
        roles=sorted(role.name for role in user.roles if role.is_active),
        profile=ProfileRead.model_validate(user.profile) if user.profile else None,
    )
