import re

from test_auth import API_HEADERS, admin_login, register_and_verify
from test_profile_photos import image_bytes


async def test_user_profile_completion_media_payout_store_and_approval_flow(auth_app):
    auth_data = await register_and_verify(auth_app)
    token = auth_data["access_token"]
    headers = {**API_HEADERS, "Authorization": f"Bearer {token}"}

    # 1. Initial profile is incomplete (0%).
    me_profile = await auth_app.client.get("/api/v1/users/me/profile", headers=headers)
    assert me_profile.status_code == 200, me_profile.text
    assert me_profile.json()["data"]["profile_completion"]["percentage"] == 0
    assert me_profile.json()["data"]["profile_completion"]["is_store_public"] is False

    # Cannot submit for approval below 100%.
    premature_submit = await auth_app.client.post(
        "/api/v1/users/me/submit-approval", headers=headers
    )
    assert premature_submit.status_code == 422

    # 2. Update academic & contact details (+45% = academic 25 + contact 20).
    patch_res = await auth_app.client.patch(
        "/api/v1/users/me/profile",
        json={
            "name": "Sarah Tasnim",
            "phone": "01712345678",
            "study_level": "university",
            "university": "nsu",
            "department": "Computer Science & Engineering",
            "year": "3rd Year",
            "city": "Dhaka",
        },
        headers=headers,
    )
    assert patch_res.status_code == 200, patch_res.text
    patch_data = patch_res.json()["data"]
    assert patch_data["user"]["full_name"] == "Sarah Tasnim"
    assert patch_data["user"]["phone_no"] == "01712345678"
    assert patch_data["profile"]["institution_slug"] == "nsu"
    assert patch_data["profile_completion"]["percentage"] == 45

    # 3. Upload avatar (+15% -> 60%) and replace it (old file deleted).
    avatar1 = await auth_app.client.post(
        "/api/v1/users/me/avatar",
        files={"avatar": ("avatar1.png", image_bytes("PNG"), "image/png")},
        headers=headers,
    )
    assert avatar1.status_code == 200, avatar1.text
    url1 = avatar1.json()["data"]["url"]
    assert url1.startswith("/storage/profile_photo/")
    assert avatar1.json()["data"]["profile_completion"]["percentage"] == 60
    assert (await auth_app.client.get(url1)).status_code == 200

    avatar2 = await auth_app.client.post(
        "/api/v1/users/me/avatar",
        files={"file": ("avatar2.webp", image_bytes("WEBP"), "image/webp")},
        headers=headers,
    )
    assert avatar2.status_code == 200, avatar2.text
    url2 = avatar2.json()["data"]["url"]
    assert url2 != url1
    assert (await auth_app.client.get(url1)).status_code == 404
    assert (await auth_app.client.get(url2)).status_code == 200

    # 4. Upload store banner (background photo) and replace it.
    banner1 = await auth_app.client.post(
        "/api/v1/users/me/store-banner",
        files={"banner": ("banner1.png", image_bytes("PNG"), "image/png")},
        headers=headers,
    )
    assert banner1.status_code == 200, banner1.text
    b_url1 = banner1.json()["data"]["url"]
    assert b_url1.startswith("/storage/store_banner/")
    assert (await auth_app.client.get(b_url1)).status_code == 200

    banner2 = await auth_app.client.post(
        "/api/v1/users/me/store-banner",
        files={"file": ("banner2.png", image_bytes("PNG"), "image/png")},
        headers=headers,
    )
    assert banner2.status_code == 200
    b_url2 = banner2.json()["data"]["url"]
    assert b_url2 != b_url1
    assert (await auth_app.client.get(b_url1)).status_code == 404
    assert (await auth_app.client.get(b_url2)).status_code == 200

    # 5. Update payout account (+15% -> 75%). First bKash, then Bank Account.
    bad_bkash = await auth_app.client.put(
        "/api/v1/users/me/payout",
        json={"payout_method": "bKash", "payout_wallet": "123"},
        headers=headers,
    )
    assert bad_bkash.status_code == 422

    bkash_ok = await auth_app.client.put(
        "/api/v1/users/me/payout",
        json={"payout_method": "bKash", "payout_wallet": "01712345678"},
        headers=headers,
    )
    assert bkash_ok.status_code == 200, bkash_ok.text
    assert bkash_ok.json()["data"]["profile_completion"]["percentage"] == 75

    bank_ok = await auth_app.client.put(
        "/api/v1/users/me/payout",
        json={
            "payout_method": "Bank Account",
            "bank_account_name": "SARAH TASNIM",
            "bank_account_number": "1060458080001",
            "bank_name": "BRAC Bank",
            "bank_district": "Dhaka",
            "bank_branch": "Bashundhara",
            "bank_phone": "01712345678",
        },
        headers=headers,
    )
    assert bank_ok.status_code == 200, bank_ok.text
    assert bank_ok.json()["data"]["profile"]["payout_wallet"] is None
    assert bank_ok.json()["data"]["profile"]["bank_name"] == "BRAC Bank"

    # 6. Check username availability before setting up store.
    avail = await auth_app.client.get(
        "/api/v1/users/check-username",
        params={"username": "sarah_cse"},
        headers=API_HEADERS,
    )
    assert avail.status_code == 200
    assert avail.json()["data"]["available"] is True

    reserved = await auth_app.client.get(
        "/api/v1/users/check-username",
        params={"username": "admin"},
        headers=API_HEADERS,
    )
    assert reserved.json()["data"]["available"] is False

    # 7. Setup store (+20% -> 100%!) -> automatically approved & public + sends single approval email.
    store_res = await auth_app.client.post(
        "/api/v1/users/me/store",
        json={
            "store_name": "Sarah's Study Hub",
            "username": "sarah_cse",
            "store_tagline": "Good Notes, Better Grades",
            "bio": "Verified CSE study guides and past midterm solutions.",
            "focus_courses": "CSE110, CSE215, MAT120",
        },
        headers=headers,
    )
    assert store_res.status_code == 200, store_res.text
    store_data = store_res.json()["data"]
    assert store_data["profile"]["has_store"] is True
    assert store_data["profile"]["store_slug"] == "sarah_cse"
    assert store_data["profile"]["avatar_url"] == url2
    assert store_data["profile"]["store_banner_url"] == b_url2
    assert store_data["profile_completion"]["percentage"] == 100
    assert store_data["profile_completion"]["is_complete"] is True
    assert store_data["profile_completion"]["is_store_public"] is True
    assert store_data["user"]["is_profile_approved"] is True
    assert store_data["user"]["profile_approval_status"] == "approved"
    assert store_data["user"]["approval_email_sent_at"] is not None

    user_email = auth_data["user"]["email"]
    approval_emails = [
        m
        for m in auth_app.email_sender.sent
        if m["to_email"] == user_email
        and "Approved" in m["subject"]
    ]
    assert len(approval_emails) == 1

    # Subsequent profile updates must NOT send duplicate approval emails.
    reupdate = await auth_app.client.patch(
        "/api/v1/users/me/profile",
        json={"bio": "Updated bio after automatic approval."},
        headers=headers,
    )
    assert reupdate.status_code == 200
    assert reupdate.json()["data"]["user"]["is_profile_approved"] is True
    approval_emails_after = [
        m
        for m in auth_app.email_sender.sent
        if m["to_email"] == user_email
        and "Approved" in m["subject"]
    ]
    assert len(approval_emails_after) == 1

    # Username check excludes self when authenticated, rejects when anonymous.
    taken_anon = await auth_app.client.get(
        "/api/v1/users/check-username",
        params={"username": "sarah_cse"},
        headers=API_HEADERS,
    )
    assert taken_anon.json()["data"]["available"] is False

    self_ok = await auth_app.client.get(
        "/api/v1/users/check-username",
        params={"username": "sarah_cse"},
        headers=headers,
    )
    assert self_ok.json()["data"]["available"] is True

    # 8. Admin portal still shows uploaded profile/banner media and idempotent oversight works without duplicate email.
    await admin_login(auth_app)
    page = await auth_app.client.get(f"/admin/users/{auth_data['user']['id']}/profile")
    assert b_url2 in page.text and url2 in page.text
    csrf_token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    approve = await auth_app.client.post(
        f"/admin/users/{auth_data['user']['id']}/approve-profile",
        data={"csrf_token": csrf_token},
        headers={"Origin": "http://testserver"},
    )
    assert approve.status_code == 303

    final_profile = await auth_app.client.get("/api/v1/users/me/profile", headers=headers)
    assert final_profile.status_code == 200
    assert final_profile.json()["data"]["profile_completion"]["is_store_public"] is True
    assert final_profile.json()["data"]["user"]["is_profile_approved"] is True
    assert len(
        [
            m
            for m in auth_app.email_sender.sent
            if m["to_email"] == user_email and "Approved" in m["subject"]
        ]
    ) == 1


async def test_open_store_with_inline_payout_and_username_conflict(auth_app):
    u1 = await register_and_verify(
        auth_app, username="creator_one", email="creator1@example.com"
    )
    u2 = await register_and_verify(
        auth_app, username="creator_two", email="creator2@example.com"
    )

    # Creator 2 cannot claim Creator 1's username.
    conflict = await auth_app.client.post(
        "/api/v1/users/me/store",
        json={"store_name": "Copy Hub", "username": "creator_one"},
        headers={**API_HEADERS, "Authorization": f"Bearer {u2['access_token']}"},
    )
    assert conflict.status_code == 409

    # Creator 1 opens store with inline bKash payout (OpenStoreModal flow).
    open_res = await auth_app.client.post(
        "/api/v1/users/me/store",
        json={
            "store_name": "Creator One Vault",
            "bio": "Handwritten lecture summaries",
            "payout_method": "Nagad",
            "payout_wallet": "01812345678",
        },
        headers={**API_HEADERS, "Authorization": f"Bearer {u1['access_token']}"},
    )
    assert open_res.status_code == 200, open_res.text
    profile = open_res.json()["data"]["profile"]
    assert profile["has_store"] is True
    assert profile["store_slug"] == "creator_one"
    assert profile["payout_method"] == "Nagad"
    assert profile["payout_wallet"] == "01812345678"
