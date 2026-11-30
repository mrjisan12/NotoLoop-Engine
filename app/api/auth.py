import hmac
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.dependencies import DBSession
from app.core.security import decode_access_token, password_fingerprint
from app.models import User
from app.permissions.policies import is_student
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
