import hashlib
import hmac
import secrets
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from threading import Lock
from time import monotonic

import bcrypt
import jwt
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app.core.config import settings

# A valid dummy hash makes unknown-account logins perform a bcrypt verification.
DUMMY_HASH = "$2b$12$LQv3c1yqBWVHxkd0LHAkCOYz6TtxbzY9J9.9jZ6ifxl7H5/fdGFO2"


def validate_password(password: str) -> str:
    if len(password) < 8 or len(password.encode("utf-8")) > 72:
        raise ValueError("Password must have at least 8 characters and at most 72 UTF-8 bytes")
    return password


async def hash_password(password: str) -> str:
    validate_password(password)
    hashed = await run_in_threadpool(
        bcrypt.hashpw, password.encode("utf-8"), bcrypt.gensalt(rounds=12)
    )
    return hashed.decode("ascii")


async def verify_password(password: str, hashed: str) -> bool:
    if len(password.encode("utf-8")) > 72:
        return False
    try:
        return await run_in_threadpool(
            bcrypt.checkpw, password.encode("utf-8"), hashed.encode("ascii")
        )
    except (ValueError, UnicodeError):
        return False


def generate_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def password_fingerprint(hashed: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.get_secret_value().encode(), hashed.encode(), hashlib.sha256
    ).hexdigest()


def create_access_token(user_id: int, password_hash: str) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        "jti": secrets.token_urlsafe(16),
        "iss": "notoloop-engine",
        "aud": "student-api",
        "type": "student_access",
        "pwd": password_fingerprint(password_hash),
    }
    return jwt.encode(payload, settings.SECRET_KEY.get_secret_value(), algorithm="HS256")


def decode_access_token(token: str) -> dict:
    return jwt.decode(
        token,
        settings.SECRET_KEY.get_secret_value(),
        algorithms=["HS256"],
        issuer="notoloop-engine",
        audience="student-api",
        options={"require": ["sub", "exp", "iat", "nbf", "jti", "type", "pwd"]},
    )


def create_admin_access_token(user_id: int, password_hash: str) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        "jti": secrets.token_urlsafe(16),
        "iss": "notoloop-engine",
        "aud": "admin-api",
        "type": "admin_access",
        "pwd": password_fingerprint(password_hash),
    }
    return jwt.encode(payload, settings.SECRET_KEY.get_secret_value(), algorithm="HS256")


def decode_admin_access_token(token: str) -> dict:
    return jwt.decode(
        token,
        settings.SECRET_KEY.get_secret_value(),
        algorithms=["HS256"],
        issuer="notoloop-engine",
        audience="admin-api",
        options={"require": ["sub", "exp", "iat", "nbf", "jti", "type", "pwd"]},
    )


def create_resource_download_token(
    user_id: int, resource_id: int, file_key: str, expires_seconds: int = 300
) -> str:
    now = datetime.now(UTC)
    key_digest = hashlib.sha256(file_key.encode("utf-8")).hexdigest()[:16]
    payload = {
        "sub": str(user_id),
        "rid": resource_id,
        "fdig": key_digest,
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(seconds=expires_seconds),
        "jti": secrets.token_urlsafe(12),
        "iss": "notoloop-engine",
        "aud": "resource-download",
        "type": "resource_download",
    }
    return jwt.encode(payload, settings.SECRET_KEY.get_secret_value(), algorithm="HS256")


def decode_resource_download_token(token: str) -> dict:
    return jwt.decode(
        token,
        settings.SECRET_KEY.get_secret_value(),
        algorithms=["HS256"],
        issuer="notoloop-engine",
        audience="resource-download",
        options={"require": ["sub", "rid", "fdig", "exp", "iat", "nbf", "jti", "type"]},
    )


class LoginRateLimiter:
    """Per-process IP limiter. Use shared storage at the proxy for multiple workers."""

    def __init__(self):
        self.attempts = defaultdict(deque)
        self.lock = Lock()

    def check(self, request: Request, channel: str) -> None:
        now = monotonic()
        key = (channel, request.client.host if request.client else "unknown")
        with self.lock:
            for old_key in list(self.attempts):
                queue = self.attempts[old_key]
                while queue and queue[0] <= now - 60:
                    queue.popleft()
                if not queue:
                    del self.attempts[old_key]
            queue = self.attempts[key]
            if len(queue) >= settings.AUTH_RATE_LIMIT_PER_MINUTE:
                raise HTTPException(
                    429,
                    "Too many authentication attempts. Try again later.",
                    headers={"Retry-After": "60"},
                )
            queue.append(now)


auth_rate_limiter = LoginRateLimiter()
