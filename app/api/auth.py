import hmac
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.dependencies import DBSession
from app.core.config import settings
from app.core.security import (
    decode_access_token,
    decode_admin_access_token,
    password_fingerprint,
)
from app.models import User
from app.permissions.catalog import permission_definition
from app.permissions.policies import can_admin, is_staff, is_student
from app.repositories.users import get_user

bearer = HTTPBearer(auto_error=False)


async def get_current_student(
    db: DBSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    unauthorized = HTTPException(
        401, "Invalid or expired access token", headers={"WWW-Authenticate": "Bearer"}
    )
    if credentials is None:
        raise unauthorized
    try:
        payload = decode_access_token(credentials.credentials)
        if payload["type"] != "student_access" or not isinstance(payload["pwd"], str):
            raise unauthorized
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise unauthorized from None
    user = await get_user(db, user_id)
    if (
        user is None
        or not is_student(user)
        or not hmac.compare_digest(payload["pwd"], password_fingerprint(user.password))
    ):
        raise unauthorized
    if settings.SIGNUP_FEE_ENABLED and user.registration_payment_status not in {"free", "paid"}:
        raise HTTPException(
            402,
            f"Registration payment of BDT {user.signup_fee_amount or 100} is required to access your account.",
        )
    return user


CurrentStudent = Annotated[User, Depends(get_current_student)]


async def get_optional_student(
    db: DBSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User | None:
    if credentials is None:
        return None
    try:
        return await get_current_student(db, credentials)
    except HTTPException:
        return None


OptionalStudent = Annotated[User | None, Depends(get_optional_student)]


async def get_optional_student_strict(
    db: DBSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User | None:
    """Return None for guests (no token), or validate and raise 401 if an expired/invalid token is sent."""
    if credentials is None:
        return None
    return await get_current_student(db, credentials)


OptionalStudentStrict = Annotated[User | None, Depends(get_optional_student_strict)]


async def get_current_staff(
    db: DBSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    unauthorized = HTTPException(
        401, "Invalid or expired admin access token", headers={"WWW-Authenticate": "Bearer"}
    )
    if credentials is None:
        raise unauthorized
    try:
        payload = decode_admin_access_token(credentials.credentials)
        if payload["type"] != "admin_access" or not isinstance(payload["pwd"], str):
            raise unauthorized
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise unauthorized from None
    user = await get_user(db, user_id)
    if (
        user is None
        or not is_staff(user)
        or not hmac.compare_digest(payload["pwd"], password_fingerprint(user.password))
    ):
        raise unauthorized
    return user


CurrentStaff = Annotated[User, Depends(get_current_staff)]


def require_api_permission(permission: str):
    permission_definition(permission)

    async def check(actor: CurrentStaff) -> User:
        if not can_admin(actor, permission):
            raise HTTPException(403, "You do not have permission to perform this action")
        return actor

    check.required_permission = permission
    return check
