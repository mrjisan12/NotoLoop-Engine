import re
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.models import (
    EmailVerification,
    Permission,
    ReferralCode,
    Role,
    User,
    UserStatus,
)
from app.repositories.users import get_user
from scripts.seed_initial_data import seed_initial_data

SIGNUP = {
    "name": "Test Student",
    "username": "student_one",
    "email": "student@example.com",
    "password": "Student-password-123",
    "confirm_password": "Student-password-123",
    "referral_code": "NOTOFREE",
    "study_level": "university",
    "institution_slug": "nsu",
}

API_HEADERS = {"X-API-Token": settings.API_TOKEN.get_secret_value()}


async def register(context, **overrides):
    return await context.client.post(
        "/api/v1/auth/signup", json=SIGNUP | overrides, headers=API_HEADERS
    )


async def verify_student_otp(context, email=SIGNUP["email"], otp=None):
    code = otp if otp is not None else context.email_sender.latest_otp(email.lower())
    return await context.client.post(
        "/api/v1/auth/verify-otp",
        json={"email": email, "otp": code},
        headers=API_HEADERS,
    )


async def register_and_verify(context, **overrides):
    res = await register(context, **overrides)
    assert res.status_code == 201, res.text
    email = (overrides.get("email") or SIGNUP["email"]).lower()
    verify = await verify_student_otp(context, email=email)
    assert verify.status_code == 200, verify.text
    return verify.json()["data"]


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
            is_verified=True,
            roles=[role],
        )
        db.add(user)
        await db.commit()
        return user.id


async def test_signup_otp_welcome_email_login_refresh_logout_and_me(auth_app):
    # 1. Signup requires matching confirm_password; referral code is optional when fee is disabled.
    mismatch = await register(auth_app, confirm_password="Different-password-123")
    assert mismatch.status_code == 422

    free_no_ref = await register(
        auth_app,
        username="NoRef_Candidate",
        email="noref_candidate@example.com",
        referral_code=None,
    )
    assert free_no_ref.status_code == 201
    free_data = free_no_ref.json()["data"]
    assert free_data["payment_required"] is False
    assert free_data["signup_fee_amount"] == 0
    assert free_data["registration_payment_status"] == "free"

    res = await register(
        auth_app,
        username="Student_ONE",
        email="STUDENT@example.com",
    )
    assert res.status_code == 201, res.text
    signup_data = res.json()["data"]
    user_data = signup_data["user"]
    assert user_data["roles"] == ["student"]
    assert user_data["username"] == "student_one"
    assert user_data["is_verified"] is False
    assert user_data["is_profile_approved"] is False
    assert user_data["is_active"] is True
    assert user_data["profile"]["study_level"] == "university"
    assert user_data["profile"]["institution_slug"] == "nsu"
    assert "password" not in user_data

    # OTP email was sent.
    otp = auth_app.email_sender.latest_otp("student@example.com")
    assert len(otp) == 6 and otp.isdigit()

    # Cannot log in before OTP verification.
    unverified_login = await student_login(auth_app, identifier="STUDENT@EXAMPLE.COM")
    assert unverified_login.status_code == 403

    # Wrong OTP fails and increments attempts.
    wrong_otp = await verify_student_otp(auth_app, email="student@example.com", otp="000000" if otp != "000000" else "111111")
    assert wrong_otp.status_code == 400

    # Valid OTP verifies account, sends welcome email, and issues tokens for NOTOFREE.
    verified = await verify_student_otp(auth_app, email="student@example.com", otp=otp)
    assert verified.status_code == 200, verified.text
    verify_data = verified.json()["data"]
    assert verify_data["user"]["is_verified"] is True
    assert verify_data["payment_required"] is False
    assert verify_data["signup_fee_amount"] == 0
    assert verify_data["registration_payment_status"] == "free"
    assert verify_data["user"]["profile"]["wallet_balance"] == 0
    assert verify_data["user"]["profile_completion"]["percentage"] == 0
    assert verify_data["user"]["profile_completion"]["is_store_public"] is False
    assert any(
        m["to_email"] == "student@example.com" and "Welcome to NotoLoop" in m["subject"]
        for m in auth_app.email_sender.sent
    )

    async with auth_app.factory() as db:
        user = await get_user(db, user_data["id"])
        assert user.password.startswith("$2b$")
        assert await verify_password(SIGNUP["password"], user.password)
        ref = await db.scalar(select(ReferralCode).where(ReferralCode.code == "NOTOFREE"))
        assert ref.used_count == 1

    # Login returns access + refresh tokens and sets refresh cookie.
    login = await student_login(auth_app, identifier="STUDENT@EXAMPLE.COM")
    assert login.status_code == 200, login.text
    assert login.headers["cache-control"] == "no-store"
    access_token = login.json()["data"]["access_token"]
    refresh_token = login.json()["data"]["refresh_token"]

    me = await auth_app.client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {access_token}", **API_HEADERS}
    )
    assert me.status_code == 200
    assert me.json()["data"]["id"] == user_data["id"]
    assert me.json()["data"]["profile_completion"]["total_count"] == 5

    # Refresh rotates refresh token and revokes the previous one.
    refreshed = await auth_app.client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_token},
        headers=API_HEADERS,
    )
    assert refreshed.status_code == 200, refreshed.text
    new_refresh = refreshed.json()["data"]["refresh_token"]
    assert new_refresh != refresh_token

    reused = await auth_app.client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_token},
        headers=API_HEADERS,
    )
    assert reused.status_code == 401

    # Logout revokes the active refresh token.
    logged_out = await auth_app.client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": new_refresh},
        headers=API_HEADERS,
    )
    assert logged_out.status_code == 200
    assert (
        await auth_app.client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": new_refresh},
            headers=API_HEADERS,
        )
    ).status_code == 401


async def test_resend_otp_cooldown_and_forgot_reset_password_flow(auth_app, monkeypatch):
    monkeypatch.setattr(settings, "OTP_RESEND_COOLDOWN_SECONDS", 45)
    await register(auth_app)

    # Immediate resend hits cooldown 429.
    too_soon = await auth_app.client.post(
        "/api/v1/auth/resend-otp",
        json={"email": SIGNUP["email"], "purpose": "signup"},
        headers=API_HEADERS,
    )
    assert too_soon.status_code == 429
    assert int(too_soon.headers["retry-after"]) > 0

    # Backdate created_at so resend succeeds.
    async with auth_app.factory() as db:
        row = await db.scalar(select(EmailVerification).order_by(EmailVerification.id.desc()))
        row.created_at = datetime.now(UTC) - timedelta(seconds=60)
        await db.commit()

    resent = await auth_app.client.post(
        "/api/v1/auth/resend-otp",
        json={"email": SIGNUP["email"], "purpose": "signup"},
        headers=API_HEADERS,
    )
    assert resent.status_code == 200
    new_otp = auth_app.email_sender.latest_otp(SIGNUP["email"])
    assert (await verify_student_otp(auth_app, otp=new_otp)).status_code == 200

    # Log in to get tokens, then trigger forgot-password & reset-password.
    login_res = await student_login(auth_app)
    old_access = login_res.json()["data"]["access_token"]
    old_refresh = login_res.json()["data"]["refresh_token"]

    forgot = await auth_app.client.post(
        "/api/v1/auth/forgot-password",
        json={"email": SIGNUP["email"]},
        headers=API_HEADERS,
    )
    assert forgot.status_code == 200
    reset_otp = auth_app.email_sender.latest_otp(SIGNUP["email"])

    reset = await auth_app.client.post(
        "/api/v1/auth/reset-password",
        json={
            "email": SIGNUP["email"],
            "otp": reset_otp,
            "new_password": "Brand-New-Password-123",
            "confirm_password": "Brand-New-Password-123",
        },
        headers=API_HEADERS,
    )
    assert reset.status_code == 200, reset.text

    # Prior access and refresh tokens are invalidated; new password works.
    assert (
        await auth_app.client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {old_access}", **API_HEADERS}
        )
    ).status_code == 401
    assert (
        await auth_app.client.post(
            "/api/v1/auth/refresh", json={"refresh_token": old_refresh}, headers=API_HEADERS
        )
    ).status_code == 401
    assert (await student_login(auth_app, password="Brand-New-Password-123")).status_code == 200


async def test_referral_code_limits_and_expiry(auth_app):
    async with auth_app.factory() as db:
        notofree = await db.scalar(select(ReferralCode).where(ReferralCode.code == "NOTOFREE"))
        notofree.max_uses = 1
        notofree.used_count = 1
        await db.commit()

    assert (await register(auth_app, referral_code="NOTOFREE")).status_code == 400

    async with auth_app.factory() as db:
        notofree = await db.scalar(select(ReferralCode).where(ReferralCode.code == "NOTOFREE"))
        notofree.max_uses = None
        notofree.used_count = 0
        notofree.expires_at = datetime.now(UTC) - timedelta(days=1)
        await db.commit()

    assert (await register(auth_app, referral_code="NOTOFREE")).status_code == 400


@pytest.mark.parametrize(
    "injected",
    [
        {"roles": ["super_admin"]},
        {"is_active": True},
        {"is_verified": True},
        {"is_profile_approved": True},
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
    assert result.json()["data"]["user"]["roles"] == ["student"]


async def test_duplicate_identity_is_rejected_case_insensitively(auth_app):
    await register_and_verify(auth_app)
    duplicate = await register(auth_app, email="STUDENT@EXAMPLE.COM", username="different_user")
    assert duplicate.status_code == 409
    assert "password" not in duplicate.text


async def test_student_and_admin_logins_are_separate(auth_app):
    await register_and_verify(auth_app)
    assert (await admin_login(auth_app, SIGNUP["username"], SIGNUP["password"])).status_code == 400
    assert (
        await student_login(auth_app, identifier="admin", password="Local-test-admin-123")
    ).status_code == 401
    assert (await student_login(auth_app, password="wrong-password")).status_code == 401
    assert (await auth_app.client.get("/api/v1/auth/me", headers=API_HEADERS)).status_code == 401


@pytest.mark.parametrize("change", ["suspend", "role", "password", "inactive-role"])
async def test_account_changes_revoke_existing_student_tokens(auth_app, change):
    data = await register_and_verify(auth_app)
    token = data["access_token"]
    async with auth_app.factory() as db:
        user = await get_user(db, data["user"]["id"])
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
    data = await register_and_verify(auth_app)
    token = data["access_token"]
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
    await register_and_verify(auth_app, password=password, confirm_password=password)
    assert (await student_login(auth_app, password=password)).status_code == 200
    assert (await student_login(auth_app, password=password.strip())).status_code == 401
    assert (
        await register(
            auth_app,
            username="long_password",
            email="other@example.com",
            password="🙂" * 20,
            confirm_password="🙂" * 20,
        )
    ).status_code == 422
    assert (await register(auth_app, password=123456789, confirm_password=123456789)).status_code == 422


async def test_seeder_is_idempotent_and_does_not_reset_password(auth_app):
    async with auth_app.factory() as db:
        user = await get_user(db, auth_app.admin_id)
        original = user.password
        before_permissions = await db.scalar(select(func.count()).select_from(Permission))
        assert before_permissions == 49
        await seed_initial_data(db)
        assert user.password == original
        assert await db.scalar(select(func.count()).select_from(User)) == 1
        assert await db.scalar(select(func.count()).select_from(Role)) == 3
        assert await db.scalar(select(func.count()).select_from(Permission)) == before_permissions
        assert await db.scalar(select(func.count()).select_from(ReferralCode)) == 2


async def test_authentication_attempts_are_limited(auth_app, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_RATE_LIMIT_PER_MINUTE", 2)
    for _ in range(2):
        assert (await student_login(auth_app)).status_code == 401
    limited = await student_login(auth_app)
    assert limited.status_code == 429
    assert limited.headers["retry-after"] == "60"


async def test_admin_profile_approval_sends_notification_email(auth_app):
    data = await register_and_verify(auth_app)
    user_id = data["user"]["id"]
    await admin_login(auth_app)
    profile_page = await auth_app.client.get(f"/admin/users/{user_id}/profile")
    assert profile_page.status_code == 200
    assert "Store &amp; Creator Hub" in profile_page.text
    assert "Receiving Payment Account" in profile_page.text
    assert "Profile completion" in profile_page.text
    assert "Approval decision" in profile_page.text

    # Admin updates store + payout fields on profile page.
    token = re.search(r'name="csrf_token" value="([^"]+)"', profile_page.text).group(1)
    save_res = await auth_app.client.post(
        f"/admin/users/{user_id}/profile",
        data={
            "csrf_token": token,
            "_profile_form": "1",
            "department": "CSE",
            "academic_year": "3rd Year",
            "store_name": "Test Hub",
            "store_slug": "test_hub",
            "store_bio": "Top notes",
            "has_store": "1",
            "payout_method": "bKash",
            "payout_wallet": "01712345678",
        },
        headers={"Origin": "http://testserver"},
    )
    assert save_res.status_code == 303, save_res.text

    # Reject sends feedback email and saves reason.
    reject_res = await auth_app.client.post(
        f"/admin/users/{user_id}/reject-profile",
        data={"csrf_token": token, "reason": "Upload a clear profile photo."},
        headers={"Origin": "http://testserver"},
    )
    assert reject_res.status_code == 303, reject_res.text
    async with auth_app.factory() as db:
        user = await get_user(db, user_id)
        assert user.is_profile_approved is False
        assert user.profile_approval_status == "rejected"
        assert user.profile_rejection_reason == "Upload a clear profile photo."
    assert any(
        m["to_email"] == "student@example.com"
        and "Action Required: NotoLoop Profile Review" in m["subject"]
        for m in auth_app.email_sender.sent
    )

    # Approve sets is_profile_approved=True, verifies store, and sends approval email.
    res = await auth_app.client.post(
        f"/admin/users/{user_id}/approve-profile",
        data={"csrf_token": token},
        headers={"Origin": "http://testserver"},
    )
    assert res.status_code == 303, res.text
    async with auth_app.factory() as db:
        user = await get_user(db, user_id)
        assert user.is_profile_approved is True
        assert user.profile_approval_status == "approved"
        assert user.profile_rejection_reason is None
        assert user.profile.is_store_verified is True
    assert any(
        m["to_email"] == "student@example.com"
        and "Your NotoLoop Profile Has Been Approved" in m["subject"]
        for m in auth_app.email_sender.sent
    )


@pytest.mark.asyncio
async def test_authenticated_student_can_change_password(auth_app):
    data = await register_and_verify(auth_app, email="pwchange@example.com", username="pwchange_u")
    headers = {**API_HEADERS, "Authorization": f"Bearer {data['access_token']}"}

    # Wrong current password -> 400
    wrong_res = await auth_app.client.post(
        "/api/v1/auth/change-password",
        json={
            "current_password": "Wrong-Password-123",
            "new_password": "Updated-Password-456",
            "confirm_password": "Updated-Password-456",
        },
        headers=headers,
    )
    assert wrong_res.status_code == 400

    # Valid change -> 200 with fresh access_token
    ok_res = await auth_app.client.post(
        "/api/v1/auth/change-password",
        json={
            "current_password": SIGNUP["password"],
            "new_password": "Updated-Password-456",
            "confirm_password": "Updated-Password-456",
        },
        headers=headers,
    )
    assert ok_res.status_code == 200, ok_res.text
    new_token = ok_res.json()["data"]["access_token"]
    assert new_token

    # Fresh token works on /auth/me; old password fails; new password succeeds
    me_res = await auth_app.client.get(
        "/api/v1/auth/me",
        headers={**API_HEADERS, "Authorization": f"Bearer {new_token}"},
    )
    assert me_res.status_code == 200
    assert (await student_login(auth_app, identifier="pwchange@example.com")).status_code == 401
    assert (
        await student_login(
            auth_app, identifier="pwchange@example.com", password="Updated-Password-456"
        )
    ).status_code == 200
