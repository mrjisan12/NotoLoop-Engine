from sqlalchemy import select
from test_admin import login, post

from app.core.config import settings
from app.models import Institution

API_HEADERS = {"X-API-Token": settings.API_TOKEN.get_secret_value()}


async def test_api_token_required_on_all_v1_endpoints(auth_app):
    for method, path in [
        ("GET", "/api/v1/study-levels"),
        ("GET", "/api/v1/institutions"),
        ("GET", "/api/v1/institutions/nsu"),
    ]:
        missing = await auth_app.client.request(method, path)
        assert missing.status_code == 401
        assert missing.json()["success"] is False

        wrong = await auth_app.client.request(method, path, headers={"X-API-Token": "wrong"})
        assert wrong.status_code == 401

        fallback = await auth_app.client.request(method, path, headers={"API_TOKEN": "1234"})
        assert fallback.status_code == 200


async def test_study_levels_and_institutions_public_endpoints(auth_app):
    levels_res = await auth_app.client.get("/api/v1/study-levels", headers=API_HEADERS)
    assert levels_res.status_code == 200, levels_res.text
    levels_body = levels_res.json()
    assert levels_body["success"] is True
    assert levels_body["status_code"] == 200
    codes = [item["code"] for item in levels_body["data"]["items"]]
    assert codes == ["university", "olevel", "alevel", "college", "school"]
    assert levels_body["data"]["items"][0]["label"] == "University"
    assert levels_body["data"]["items"][0]["badge"] == "Higher Ed"

    uni_res = await auth_app.client.get(
        "/api/v1/institutions",
        params={"study_level": "university"},
        headers=API_HEADERS,
    )
    assert uni_res.status_code == 200, uni_res.text
    uni_data = uni_res.json()["data"]
    assert uni_data["study_level"] == "university"
    assert uni_data["total"] == 15
    assert len(uni_data["items"]) == 15
    popular_flags = [item["is_popular"] for item in uni_data["items"]]
    assert all(not flag for flag in popular_flags)

    async with auth_app.factory() as db:
        nsu_row = await db.scalar(select(Institution).where(Institution.slug == "nsu"))
        nsu_row.is_popular = True
        await db.commit()

    search_res = await auth_app.client.get(
        "/api/v1/institutions",
        params={"study_level": "university", "search": "nsu", "popular_only": "true", "limit": 5},
        headers=API_HEADERS,
    )
    assert search_res.status_code == 200
    assert [item["slug"] for item in search_res.json()["data"]["items"]] == ["nsu"]

    detail_by_slug = await auth_app.client.get("/api/v1/institutions/nsu", headers=API_HEADERS)
    assert detail_by_slug.status_code == 200
    nsu = detail_by_slug.json()["data"]
    assert nsu["name"] == "North South University"

    detail_by_id = await auth_app.client.get(
        f"/api/v1/institutions/{nsu['id']}", headers=API_HEADERS
    )
    assert detail_by_id.status_code == 200
    assert detail_by_id.json()["data"]["slug"] == "nsu"

    missing_res = await auth_app.client.get("/api/v1/institutions/does_not_exist", headers=API_HEADERS)
    assert missing_res.status_code == 404


async def test_suggest_custom_institution_during_signup_and_admin_portal_approval(auth_app):
    # 1. During signup (no Bearer JWT needed, only X-API-Token), student submits custom institution.
    suggest_res = await auth_app.client.post(
        "/api/v1/institutions/suggest",
        json={
            "study_level": "university",
            "name": "Custom Tech University",
            "short_name": "CTU",
            "location": "Gazipur",
        },
        headers=API_HEADERS,
    )
    assert suggest_res.status_code == 201, suggest_res.text
    suggested = suggest_res.json()["data"]
    assert suggested["is_verified"] is False
    assert suggested["is_active"] is True
    assert suggested["slug"] == "ctu"

    # 2. Submitting the same unverified name again reuses the pending record idempotently.
    duplicate_pending = await auth_app.client.post(
        "/api/v1/institutions/suggest",
        json={"study_level": "university", "name": "custom tech university"},
        headers=API_HEADERS,
    )
    assert duplicate_pending.status_code == 200
    assert duplicate_pending.json()["data"]["id"] == suggested["id"]

    # 3. Suggesting an already verified institution returns 409.
    already_verified = await auth_app.client.post(
        "/api/v1/institutions/suggest",
        json={"study_level": "university", "name": "North South University"},
        headers=API_HEADERS,
    )
    assert already_verified.status_code == 409

    # 4. Pending suggestion is hidden from public list & detail until admin approves it.
    pub_list = await auth_app.client.get(
        "/api/v1/institutions", params={"search": "Custom Tech"}, headers=API_HEADERS
    )
    assert pub_list.json()["data"]["total"] == 0
    assert (
        await auth_app.client.get(f"/api/v1/institutions/{suggested['id']}", headers=API_HEADERS)
    ).status_code == 404

    # 5. Student signs up with the pending custom institution attached to their profile and verifies OTP.
    signup_res = await auth_app.client.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "Custom Student",
            "username": "custom_student",
            "email": "custom@example.com",
            "password": "Student-password-123",
            "confirm_password": "Student-password-123",
            "referral_code": "NOTOFREE",
            "profile": {"study_level": "university", "institution_id": suggested["id"]},
        },
        headers=API_HEADERS,
    )
    assert signup_res.status_code == 201, signup_res.text
    assert signup_res.json()["data"]["user"]["profile"]["institution_id"] == suggested["id"]
    assert signup_res.json()["data"]["user"]["profile"]["institution_name"] == "Custom Tech University"
    otp = auth_app.email_sender.latest_otp("custom@example.com")
    assert (
        await auth_app.client.post(
            "/api/v1/auth/verify-otp",
            json={"email": "custom@example.com", "otp": otp},
            headers=API_HEADERS,
        )
    ).status_code == 200

    # 6. Admin reviews pending institutions in the FastAPI Admin Portal, edits & approves it.
    await login(auth_app)
    pending_page = await auth_app.client.get("/admin/setup/institutions?status=pending")
    assert pending_page.status_code == 200
    assert "Custom Tech University" in pending_page.text

    edit_res = await post(
        auth_app,
        f"/admin/setup/institutions/{suggested['id']}/edit",
        {
            "study_level_id": str(suggested["study_level_id"]),
            "name": "Custom Technology University",
            "short_name": "CTU",
            "category": "Private University",
            "location": "Gazipur, Dhaka",
            "is_active": "1",
            "is_verified": "0",
        },
    )
    assert edit_res.status_code == 303, edit_res.text

    approve_res = await post(auth_app, f"/admin/setup/institutions/{suggested['id']}/approve")
    assert approve_res.status_code == 303, approve_res.text

    # 7. After approval, it appears in the public dropdown AND student profile reflects the edited name.
    pub_after = await auth_app.client.get(
        "/api/v1/institutions", params={"search": "CTU"}, headers=API_HEADERS
    )
    assert pub_after.json()["data"]["total"] == 1
    assert pub_after.json()["data"]["items"][0]["name"] == "Custom Technology University"
    assert pub_after.json()["data"]["items"][0]["is_verified"] is True

    login_res = await auth_app.client.post(
        "/api/v1/auth/login",
        json={"identifier": "custom_student", "password": "Student-password-123"},
        headers=API_HEADERS,
    )
    assert login_res.status_code == 200
    assert login_res.json()["data"]["user"]["profile"]["institution_name"] == "Custom Technology University"


async def test_removed_admin_api_routes_return_404(auth_app):
    res = await auth_app.client.post("/api/v1/admin/auth/login", headers=API_HEADERS)
    assert res.status_code == 404
    res2 = await auth_app.client.get("/api/v1/admin/institutions", headers=API_HEADERS)
    assert res2.status_code == 404
