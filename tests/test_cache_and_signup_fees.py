import pytest

from app.core.cache import response_cache
from app.core.config import settings
from tests.test_auth import register, student_login, verify_student_otp

API_HEADERS = {"X-API-Token": settings.API_TOKEN.get_secret_value()}


@pytest.mark.asyncio
async def test_signup_without_referral_requires_100_bdt_and_blocks_jwt(auth_app, monkeypatch):
    monkeypatch.setattr(settings, "SIGNUP_FEE_ENABLED", True)
    res = await register(
        auth_app,
        username="no_ref_student",
        email="noref@example.com",
        referral_code=None,
    )
    assert res.status_code == 201, res.text
    data = res.json()["data"]
    assert data["payment_required"] is True
    assert data["signup_fee_amount"] == 100
    assert data["registration_payment_status"] == "payment_required"


@pytest.mark.asyncio
async def test_legacy_payment_required_user_can_login_when_signup_fee_disabled(
    auth_app, monkeypatch
):
    monkeypatch.setattr(settings, "SIGNUP_FEE_ENABLED", True)
    res = await register(
        auth_app,
        username="legacy_fee_student",
        email="legacyfee@example.com",
        referral_code=None,
    )
    assert res.status_code == 201, res.text
    otp = auth_app.email_sender.latest_otp("legacyfee@example.com")
    verify_res = await verify_student_otp(auth_app, email="legacyfee@example.com", otp=otp)
    assert verify_res.status_code == 200
    assert verify_res.json()["data"]["payment_required"] is True

    # Now signup fee is disabled -> user should be able to sign in seamlessly
    monkeypatch.setattr(settings, "SIGNUP_FEE_ENABLED", False)
    login_res = await student_login(auth_app, identifier="legacyfee@example.com")
    assert login_res.status_code == 200, login_res.text
    login_data = login_res.json()["data"]
    assert login_data["access_token"]
    assert login_data["user"]["registration_payment_status"] == "free"
    assert data["user"]["signup_fee_amount"] == 100
    assert data["user"]["registration_payment_status"] == "payment_required"

    otp = auth_app.email_sender.latest_otp("noref@example.com")
    verify_res = await verify_student_otp(auth_app, email="noref@example.com", otp=otp)
    assert verify_res.status_code == 200, verify_res.text
    verify_data = verify_res.json()["data"]
    assert verify_data["payment_required"] is True
    assert verify_data["signup_fee_amount"] == 100
    assert verify_data["registration_payment_status"] == "payment_required"
    assert verify_data["access_token"] is None
    assert verify_data["refresh_token"] is None
    assert verify_data["user"]["is_verified"] is True

    login_res = await student_login(auth_app, identifier="noref@example.com")
    assert login_res.status_code == 402


@pytest.mark.asyncio
async def test_signup_with_non_notofree_code_still_requires_100_bdt(auth_app, monkeypatch):
    monkeypatch.setattr(settings, "SIGNUP_FEE_ENABLED", True)
    res = await register(
        auth_app,
        username="other_ref_student",
        email="otherref@example.com",
        referral_code="NOTO50",
    )
    assert res.status_code == 201, res.text
    data = res.json()["data"]
    assert data["payment_required"] is True
    assert data["signup_fee_amount"] == 100
    assert data["registration_payment_status"] == "payment_required"


@pytest.mark.asyncio
async def test_legacy_payment_required_user_can_login_when_signup_fee_disabled(
    auth_app, monkeypatch
):
    monkeypatch.setattr(settings, "SIGNUP_FEE_ENABLED", True)
    res = await register(
        auth_app,
        username="legacy_fee_student",
        email="legacyfee@example.com",
        referral_code=None,
    )
    assert res.status_code == 201, res.text
    otp = auth_app.email_sender.latest_otp("legacyfee@example.com")
    verify_res = await verify_student_otp(auth_app, email="legacyfee@example.com", otp=otp)
    assert verify_res.status_code == 200
    assert verify_res.json()["data"]["payment_required"] is True

    # Now signup fee is disabled -> user should be able to sign in seamlessly
    monkeypatch.setattr(settings, "SIGNUP_FEE_ENABLED", False)
    login_res = await student_login(auth_app, identifier="legacyfee@example.com")
    assert login_res.status_code == 200, login_res.text
    login_data = login_res.json()["data"]
    assert login_data["access_token"]
    assert login_data["user"]["registration_payment_status"] == "free"


@pytest.mark.asyncio
async def test_signup_with_lowercase_notofree_is_free_and_issues_tokens(auth_app):
    res = await register(
        auth_app,
        username="free_student",
        email="free@example.com",
        referral_code="  notofree ",
    )
    assert res.status_code == 201, res.text
    data = res.json()["data"]
    assert data["payment_required"] is False
    assert data["signup_fee_amount"] == 0
    assert data["registration_payment_status"] == "free"

    otp = auth_app.email_sender.latest_otp("free@example.com")
    verify_res = await verify_student_otp(auth_app, email="free@example.com", otp=otp)
    assert verify_res.status_code == 200, verify_res.text
    verify_data = verify_res.json()["data"]
    assert verify_data["payment_required"] is False
    assert verify_data["access_token"]
    assert verify_data["refresh_token"]


@pytest.mark.asyncio
async def test_public_endpoints_return_etag_cache_control_and_304(auth_app):
    endpoints = [
        "/api/v1/study-levels",
        "/api/v1/document-types",
        "/api/v1/institutions",
        "/api/v1/resources",
        "/api/v1/resources/trending",
        "/api/v1/resources/filters",
        "/api/v1/stores/popular",
    ]
    for path in endpoints:
        first = await auth_app.client.get(path, headers=API_HEADERS)
        assert first.status_code == 200, f"{path}: {first.text}"
        assert "etag" in first.headers
        assert "max-age=" in first.headers.get("cache-control", "")

        etag = first.headers["etag"]
        second = await auth_app.client.get(
            path, headers={**API_HEADERS, "If-None-Match": etag}
        )
        assert second.status_code == 304, f"{path} expected 304, got {second.status_code}"

    # Verify prefix invalidation clears matching entries.
    assert response_cache.get("academic:study-levels") is not None
    response_cache.invalidate_prefix("academic:")
    assert response_cache.get("academic:study-levels") is None
