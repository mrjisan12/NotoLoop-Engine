import re
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.models import Permission, Role, User, UserStatus
from app.repositories.users import get_user
from scripts.seed_initial_data import seed_initial_data

SIGNUP = {
    "full_name": "Test Student",
    "username": "student_one",
    "email": "student@example.com",
    "password": "Student-password-123",
}


API_HEADERS = {"X-API-Token": settings.API_TOKEN.get_secret_value()}


async def register(context, **overrides):
    return await context.client.post(
        "/api/v1/auth/signup", json=SIGNUP | overrides, headers=API_HEADERS
    )


async def student_login(context, **overrides):
    return await context.client.post(
        "/api/v1/auth/login",
        json={"identifier": SIGNUP["username"], "password": SIGNUP["password"]} | overrides,
        headers=API_HEADERS,
    )


async def admin_login(context, username="admin", password="Local-test-admin-123"):
    page = await context.client.get("/admin/login")
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    return await context.client.post(
        "/admin/login",
        data={"username": username, "password": password, "csrf_token": token},
        headers={"Origin": "http://testserver"},
    )


async def add_moderator(context):
    async with context.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == "moderator"))
        user = User(
            full_name="Moderator",
            username="moderator",
            email="moderator@example.com",
            password=await hash_password("Moderator-password-123"),
            roles=[role],
        )
        db.add(user)
        await db.commit()
        return user.id


async def test_signup_login_and_authenticated_student(auth_app):
    result = await register(
        auth_app,
        username="Student_ONE",
        email="STUDENT@example.com",
        profile={"study_level": "university", "academic_year": "2026"},
    )
    assert result.status_code == 201, result.text
    data = result.json()["data"]
    assert data["roles"] == ["student"]
    assert data["username"] == "student_one"
    assert data["profile"]["study_level"] == "university"
    assert "password" not in data
    assert data["email_verified_at"] is None
    async with auth_app.factory() as db:
        user = await get_user(db, data["id"])
        assert user.password.startswith("$2b$")
        assert await verify_password(SIGNUP["password"], user.password)

    login = await student_login(auth_app, identifier="STUDENT@EXAMPLE.COM")
    assert login.status_code == 200, login.text
    assert login.headers["cache-control"] == "no-store"
    token = login.json()["data"]["access_token"]
    me = await auth_app.client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}", **API_HEADERS}
    )
    assert me.status_code == 200
    assert me.json()["data"]["id"] == data["id"]


@pytest.mark.parametrize(
    "injected",
    [
        {"roles": ["super_admin"]},
        {"is_active": True},
        {"status": "active"},
        {"email_verified_at": "2026-01-01"},
    ],
)
async def test_signup_rejects_privileged_fields(auth_app, injected):
    result = await register(auth_app, **injected)
    assert result.status_code == 422


async def test_signup_never_uses_a_privileged_default_role(auth_app):
    async with auth_app.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == "super_admin"))
        role.is_default = True
        await db.commit()
    result = await register(auth_app)
    assert result.status_code == 201
    assert result.json()["data"]["roles"] == ["student"]


async def test_duplicate_identity_is_rejected_case_insensitively(auth_app):
    assert (await register(auth_app)).status_code == 201
    duplicate = await register(auth_app, email="STUDENT@EXAMPLE.COM", username="different_user")
    assert duplicate.status_code == 409
    assert "password" not in duplicate.text


async def test_student_and_admin_logins_are_separate(auth_app):
    await register(auth_app)
    assert (await admin_login(auth_app, SIGNUP["username"], SIGNUP["password"])).status_code == 400
    assert (
        await student_login(auth_app, identifier="admin", password="Local-test-admin-123")
    ).status_code == 401
    assert (await student_login(auth_app, password="wrong-password")).status_code == 401
    assert (await auth_app.client.get("/api/v1/auth/me", headers=API_HEADERS)).status_code == 401


@pytest.mark.parametrize("change", ["suspend", "role", "password", "inactive-role"])
async def test_account_changes_revoke_existing_student_tokens(auth_app, change):
    created = await register(auth_app)
    login = await student_login(auth_app)
    token = login.json()["data"]["access_token"]
    async with auth_app.factory() as db:
        user = await get_user(db, created.json()["data"]["id"])
        if change == "suspend":
            user.status = UserStatus.SUSPENDED
        elif change == "role":
            user.roles.append(await db.scalar(select(Role).where(Role.name == "moderator")))
        elif change == "password":
            user.password = await hash_password("Changed-password-123")
        else:
            user.roles[0].is_active = False
        await db.commit()
    result = await auth_app.client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}", **API_HEADERS}
    )
    assert result.status_code == 401


@pytest.mark.parametrize("tamper", ["expired", "signature", "type"])
async def test_invalid_tokens_are_rejected(auth_app, tamper):
    await register(auth_app)
    token = (await student_login(auth_app)).json()["data"]["access_token"]
    payload = jwt.decode(token, options={"verify_signature": False})
    if tamper == "expired":
        payload["exp"] = datetime.now(UTC) - timedelta(seconds=1)
    elif tamper == "type":
        payload["type"] = "admin"
    secret = (
        "wrong-signing-key-with-more-than-32-characters"
        if tamper == "signature"
        else settings.SECRET_KEY.get_secret_value()
    )
    changed = jwt.encode(payload, secret, algorithm="HS256")
    result = await auth_app.client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {changed}", **API_HEADERS}
    )
    assert result.status_code == 401


async def test_passwords_preserve_spaces_and_reject_bcrypt_truncation(auth_app):
    password = "  Password-with-spaces  "
    assert (await register(auth_app, password=password)).status_code == 201
    assert (await student_login(auth_app, password=password)).status_code == 200
    assert (await student_login(auth_app, password=password.strip())).status_code == 401
    assert (
        await register(
            auth_app, username="long_password", email="other@example.com", password="🙂" * 20
        )
    ).status_code == 422
    assert (await register(auth_app, password=123456789)).status_code == 422


async def test_seeder_is_idempotent_and_does_not_reset_password(auth_app):
    async with auth_app.factory() as db:
        user = await get_user(db, auth_app.admin_id)
        original = user.password
        await seed_initial_data(db)
        assert user.password == original
        assert await db.scalar(select(func.count()).select_from(User)) == 1
        assert await db.scalar(select(func.count()).select_from(Role)) == 3
        assert await db.scalar(select(func.count()).select_from(Permission)) == 32


async def test_authentication_attempts_are_limited(auth_app, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_RATE_LIMIT_PER_MINUTE", 2)
    for _ in range(2):
        assert (await student_login(auth_app)).status_code == 401
    limited = await student_login(auth_app)
    assert limited.status_code == 429
    assert limited.headers["retry-after"] == "60"
