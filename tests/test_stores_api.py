import re

from test_auth import API_HEADERS, admin_login, register_and_verify
from test_profile_photos import image_bytes

from app.models import (
    Institution,
    ResourceDocType,
    ResourceStatus,
    StoreResource,
    StoreReview,
    User,
    UserStatus,
)


async def _create_approved_store(
    auth_app,
    *,
    email: str = "seller_store@nsu.edu.bd",
    full_name: str = "Sarah Tasnim",
    store_name: str = "Sarah's Study Hub",
    store_slug: str = "sarah_cse",
    bio: str = "Clean lecture notes, verified past exam solutions, and concise exam guides.",
    approve: bool = True,
):
    auth_data = await register_and_verify(
        auth_app, email=email, name=full_name, username=store_slug
    )
    token = auth_data["access_token"]
    headers = {**API_HEADERS, "Authorization": f"Bearer {token}"}

    await auth_app.client.patch(
        "/api/v1/users/me/profile",
        json={
            "name": full_name,
            "phone": "01794882910",
            "study_level": "university",
            "university": "nsu",
            "department": "Computer Science & Engineering",
            "year": "3rd Year",
            "student_id_number": "2021-2-14-042",
        },
        headers=headers,
    )
    await auth_app.client.post(
        "/api/v1/users/me/avatar",
        files={"avatar": ("avatar.png", image_bytes("PNG"), "image/png")},
        headers=headers,
    )
    await auth_app.client.post(
        "/api/v1/users/me/store-banner",
        files={"banner": ("banner.png", image_bytes("PNG"), "image/png")},
        headers=headers,
    )
    store_res = await auth_app.client.post(
        "/api/v1/users/me/store",
        json={
            "store_name": store_name,
            "username": store_slug,
            "store_tagline": "Making CSE less painful since 2024",
            "bio": bio,
            "focus_courses": "CSE110, MAT120, CSE220",
            "payout_method": "bKash",
            "payout_wallet": "01794882910",
        },
        headers=headers,
    )
    assert store_res.status_code == 200, store_res.text
    user_id = auth_data["user"]["id"]

    if approve:
        await admin_login(auth_app)
        page = await auth_app.client.get(f"/admin/users/{user_id}/profile")
        match = re.search(r'name="csrf_token" value="([^"]+)"', page.text)
        assert match is not None, page.text
        approve_res = await auth_app.client.post(
            f"/admin/users/{user_id}/approve-profile",
            data={"csrf_token": match.group(1)},
            headers={"Origin": "http://testserver"},
        )
        assert approve_res.status_code == 303, approve_res.text

    return user_id, headers


async def test_public_storefronts_popular_profile_resources_reviews(auth_app):
    # Approved public store
    seller_id, _ = await _create_approved_store(auth_app, approve=True)
    # Second store that is NOT approved yet must stay hidden from public storefront routes.
    await _create_approved_store(
        auth_app,
        email="pending_seller@bracu.ac.bd",
        full_name="Pending Seller",
        store_name="Pending Store",
        store_slug="pending_hub",
        approve=False,
    )

    # Seed published & draft/unlisted resources + buyer reviews for approved store
    async with auth_app.factory() as db:
        from sqlalchemy import select

        nsu = await db.scalar(select(Institution).where(Institution.slug == "nsu"))
        assert nsu is not None

        note = StoreResource(
            seller_id=seller_id,
            institution_id=nsu.id,
            slug="nsu-cse110-complete-notes",
            title="NSU CSE110 Complete Notes",
            course_code="CSE110",
            course_name="Programming Language I",
            department="Computer Science & Engineering",
            doc_type=ResourceDocType.NOTES.value,
            description="Complete trace tables and solved midterms",
            price=99,
            original_price=150,
            page_count=48,
            status=ResourceStatus.PUBLISHED.value,
            is_active=True,
            sales_count=142,
            downloads_count=420,
            rating_avg=4.9,
            reviews_count=2,
        )
        qb = StoreResource(
            seller_id=seller_id,
            institution_id=nsu.id,
            slug="nsu-cse220-question-bank",
            title="NSU CSE220 Past Midterm Question Bank",
            course_code="CSE220",
            doc_type=ResourceDocType.QUESTION_BANK.value,
            price=120,
            page_count=32,
            status=ResourceStatus.PUBLISHED.value,
            is_active=True,
            sales_count=65,
            rating_avg=4.8,
            reviews_count=1,
        )
        guide = StoreResource(
            seller_id=seller_id,
            institution_id=nsu.id,
            slug="mat120-formula-sheet",
            title="MAT120 Calculus Formula Sheet",
            course_code="MAT120",
            doc_type=ResourceDocType.FORMULA_SHEET.value,
            price=60,
            page_count=6,
            status=ResourceStatus.PUBLISHED.value,
            is_active=True,
            sales_count=27,
            rating_avg=5.0,
            reviews_count=1,
        )
        draft_note = StoreResource(
            seller_id=seller_id,
            institution_id=nsu.id,
            slug="secret-draft-note",
            title="Unpublished Draft Note",
            course_code="CSE499",
            doc_type=ResourceDocType.NOTES.value,
            price=200,
            status=ResourceStatus.DRAFT.value,
            is_active=True,
        )
        db.add_all([note, qb, guide, draft_note])
        await db.flush()

        db.add_all(
            [
                StoreReview(
                    store_owner_id=seller_id,
                    resource_id=note.id,
                    reviewer_name="Fahim Shakil",
                    reviewer_institution="NSU • ECE",
                    resource_title=note.title,
                    rating=5,
                    comment="Cleanest tracing tables for CSE110!",
                    is_verified_purchase=True,
                ),
                StoreReview(
                    store_owner_id=seller_id,
                    resource_id=qb.id,
                    reviewer_name="Sabrina Rahman",
                    reviewer_institution="IUB • BBA",
                    resource_title=qb.title,
                    rating=5,
                    comment="Saved my midterm prep.",
                    is_verified_purchase=True,
                ),
                StoreReview(
                    store_owner_id=seller_id,
                    resource_id=guide.id,
                    reviewer_name="Tahmid Hasan",
                    reviewer_institution="BRAC • CSE",
                    resource_title=guide.title,
                    rating=4,
                    comment="Concise formula sheet.",
                    is_verified_purchase=True,
                ),
            ]
        )
        await db.commit()

    # 1. Popular stores returns only approved store
    pop_res = await auth_app.client.get("/api/v1/stores/popular", headers=API_HEADERS)
    assert pop_res.status_code == 200, pop_res.text
    pop_data = pop_res.json()["data"]
    assert pop_data["total"] == 1
    assert pop_data["items"][0]["store_slug"] == "sarah_cse"
    assert pop_data["items"][0]["sales_count"] == 234
    assert pop_data["items"][0]["resources_count"] == 3
    assert pop_data["items"][0]["rating"] == 4.7

    # Filters on popular stores
    assert (
        await auth_app.client.get(
            "/api/v1/stores/popular?study_level=university&institution=nsu&search=sarah",
            headers=API_HEADERS,
        )
    ).json()["data"]["total"] == 1
    assert (
        await auth_app.client.get(
            "/api/v1/stores/popular?study_level=olevel", headers=API_HEADERS
        )
    ).json()["data"]["total"] == 0

    # 2. Unapproved or unknown stores return 404
    assert (
        await auth_app.client.get("/api/v1/stores/pending_hub", headers=API_HEADERS)
    ).status_code == 404
    assert (
        await auth_app.client.get("/api/v1/stores/does_not_exist", headers=API_HEADERS)
    ).status_code == 404

    # 3. Get public store profile
    detail_res = await auth_app.client.get("/api/v1/stores/sarah_cse", headers=API_HEADERS)
    assert detail_res.status_code == 200, detail_res.text
    detail = detail_res.json()["data"]
    assert detail["store_name"] == "Sarah's Study Hub"
    assert detail["university"] == "North South University"
    assert detail["focus_courses"] == ["CSE110", "MAT120", "CSE220"]
    assert detail["doc_type_counts"] == {
        "all": 3,
        "notes": 1,
        "question_banks": 1,
        "guides": 1,
        "reviews": 3,
    }
    assert detail["is_following"] is False
    assert detail["avatar_url"].startswith("/storage/profile_photo/")
    assert detail["banner_url"].startswith("/storage/store_banner/")

    # 4. Store resources & doc_type filters (excludes Draft)
    all_resources = await auth_app.client.get(
        "/api/v1/stores/sarah_cse/resources", headers=API_HEADERS
    )
    assert all_resources.status_code == 200
    assert all_resources.json()["data"]["total"] == 3

    notes_only = await auth_app.client.get(
        "/api/v1/stores/sarah_cse/resources?doc_type=Notes", headers=API_HEADERS
    )
    assert notes_only.status_code == 200
    assert notes_only.json()["data"]["total"] == 1
    assert notes_only.json()["data"]["items"][0]["slug"] == "nsu-cse110-complete-notes"

    qb_only = await auth_app.client.get(
        "/api/v1/stores/sarah_cse/resources?doc_type=Question+Banks", headers=API_HEADERS
    )
    assert qb_only.status_code == 200
    assert qb_only.json()["data"]["total"] == 1
    assert qb_only.json()["data"]["items"][0]["doc_type"] == "Question Bank"

    guides_only = await auth_app.client.get(
        "/api/v1/stores/sarah_cse/resources?doc_type=Guides", headers=API_HEADERS
    )
    assert guides_only.status_code == 200
    assert guides_only.json()["data"]["total"] == 1
    assert guides_only.json()["data"]["items"][0]["doc_type"] == "Formula Sheet"

    invalid_type = await auth_app.client.get(
        "/api/v1/stores/sarah_cse/resources?doc_type=InvalidType", headers=API_HEADERS
    )
    assert invalid_type.status_code == 422

    # 5. Paginated reviews
    rev_page1 = await auth_app.client.get(
        "/api/v1/stores/sarah_cse/reviews?page=1&limit=2", headers=API_HEADERS
    )
    assert rev_page1.status_code == 200, rev_page1.text
    rev_data = rev_page1.json()["data"]
    assert rev_data["total"] == 3
    assert rev_data["total_pages"] == 2
    assert len(rev_data["items"]) == 2
    assert rev_data["summary"]["average_rating"] == 4.7
    assert rev_data["summary"]["positive_percentage"] == 100
    assert rev_data["summary"]["rating_breakdown"] == {"5": 2, "4": 1, "3": 0, "2": 0, "1": 0}


async def test_store_follow_unfollow_and_message_flows(auth_app):
    _, seller_headers = await _create_approved_store(
        auth_app,
        email="owner_follow@nsu.edu.bd",
        full_name="Sarah Tasnim",
        store_slug="sarah_hub",
        approve=True,
    )
    buyer_auth = await register_and_verify(
        auth_app,
        email="buyer_student@bracu.ac.bd",
        name="Tanvir Hasan",
        username="tanvir_bracu",
    )
    buyer_headers = {**API_HEADERS, "Authorization": f"Bearer {buyer_auth['access_token']}"}

    # Unauthenticated follow rejected
    assert (
        await auth_app.client.post("/api/v1/stores/sarah_hub/follow", headers=API_HEADERS)
    ).status_code == 401

    # Self-follow rejected
    self_follow = await auth_app.client.post(
        "/api/v1/stores/sarah_hub/follow", headers=seller_headers
    )
    assert self_follow.status_code == 400

    # Follow & idempotent repeat follow
    follow_res = await auth_app.client.post(
        "/api/v1/stores/sarah_hub/follow", headers=buyer_headers
    )
    assert follow_res.status_code == 201, follow_res.text
    assert follow_res.json()["data"] == {
        "store_username": "sarah_hub",
        "is_following": True,
        "followers_count": 1,
    }

    repeat_follow = await auth_app.client.post(
        "/api/v1/stores/sarah_hub/follow", headers=buyer_headers
    )
    assert repeat_follow.status_code == 200
    assert repeat_follow.json()["data"]["followers_count"] == 1

    # Store detail reflects viewer's follow status
    viewer_store = await auth_app.client.get(
        "/api/v1/stores/sarah_hub", headers=buyer_headers
    )
    assert viewer_store.json()["data"]["is_following"] is True
    assert viewer_store.json()["data"]["followers_count"] == 1

    # Unfollow
    unfollow_res = await auth_app.client.delete(
        "/api/v1/stores/sarah_hub/follow", headers=buyer_headers
    )
    assert unfollow_res.status_code == 200
    assert unfollow_res.json()["data"] == {
        "store_username": "sarah_hub",
        "is_following": False,
        "followers_count": 0,
    }

    # Guest (unauthenticated) messages are rejected with 401
    guest_rejected = await auth_app.client.post(
        "/api/v1/stores/sarah_hub/message",
        json={
            "sender_name": "Guest Student",
            "sender_email": "guest@example.com",
            "subject": "Syllabus check",
            "message": "Is this updated for Fall 2026?",
        },
        headers=API_HEADERS,
    )
    assert guest_rejected.status_code == 401

    # Self-message rejected
    self_msg = await auth_app.client.post(
        "/api/v1/stores/sarah_hub/message",
        json={"message": "Testing self message check."},
        headers=seller_headers,
    )
    assert self_msg.status_code == 400

    # Message as authenticated student (auto-fills sender_name & sender_email)
    msg_res = await auth_app.client.post(
        "/api/v1/stores/sarah_hub/message",
        json={
            "subject": "Question about CSE110 Fall 2026 syllabus",
            "message": "Hi Sarah, does your CSE110 pack include recursion trace tables?",
        },
        headers=buyer_headers,
    )
    assert msg_res.status_code == 201, msg_res.text
    msg_data = msg_res.json()["data"]
    assert msg_data["sender_name"] == "Tanvir Hasan"
    assert msg_data["sender_email"] == "buyer_student@bracu.ac.bd"
    assert any(
        item["to_email"] == "owner_follow@nsu.edu.bd"
        and "[NotoLoop Store Inquiry]" in item["subject"]
        for item in auth_app.email_sender.sent
    )

    # Blocked/deactivated user's store disappears from public endpoints
    async with auth_app.factory() as db:
        owner = await db.get(User, (await auth_app.client.get("/api/v1/stores/sarah_hub", headers=API_HEADERS)).json()["data"]["id"])
        assert owner is not None
        owner.status = UserStatus.SUSPENDED
        await db.commit()

    assert (
        await auth_app.client.get("/api/v1/stores/sarah_hub", headers=API_HEADERS)
    ).status_code == 404
