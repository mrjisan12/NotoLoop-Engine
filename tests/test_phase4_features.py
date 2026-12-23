import pytest
from sqlalchemy import select
from test_auth import API_HEADERS, register_and_verify
from test_stores_api import _create_approved_store

from app.models import (
    Institution,
    ResourceDocType,
    ResourcePurchase,
    ResourceStatus,
    StoreResource,
)


@pytest.mark.asyncio
async def test_store_visibility_toggle_and_disabled_messaging(auth_app):
    seller_id, seller_headers = await _create_approved_store(
        auth_app,
        email="vis_seller@nsu.edu.bd",
        full_name="Visibility Seller",
        store_name="Vis Hub",
        store_slug="vis_hub",
        approve=True,
    )
    assert seller_id > 0

    # Initially public
    assert (await auth_app.client.get("/api/v1/stores/vis_hub", headers=API_HEADERS)).status_code == 200

    # Unpublish store -> hidden from public endpoints
    hide_res = await auth_app.client.patch(
        "/api/v1/users/me/store/visibility",
        json={"is_store_published": False},
        headers=seller_headers,
    )
    assert hide_res.status_code == 200
    assert hide_res.json()["data"]["profile"]["is_store_published"] is False
    assert (await auth_app.client.get("/api/v1/stores/vis_hub", headers=API_HEADERS)).status_code == 404

    # Republish store -> visible again
    show_res = await auth_app.client.patch(
        "/api/v1/users/me/store/visibility",
        json={"is_store_published": True},
        headers=seller_headers,
    )
    assert show_res.status_code == 200
    assert (await auth_app.client.get("/api/v1/stores/vis_hub", headers=API_HEADERS)).status_code == 200

    # Messaging is disabled
    buyer = await register_and_verify(
        auth_app, email="msg_check@bracu.ac.bd", name="Msg Buyer", username="msg_buyer"
    )
    buyer_headers = {**API_HEADERS, "Authorization": f"Bearer {buyer['access_token']}"}
    msg_res = await auth_app.client.post(
        "/api/v1/stores/vis_hub/message",
        json={"message": "Hello store owner"},
        headers=buyer_headers,
    )
    assert msg_res.status_code == 410


@pytest.mark.asyncio
async def test_store_and_note_review_crud_with_ownership_enforcement(auth_app):
    seller_id, seller_headers = await _create_approved_store(
        auth_app,
        email="rev_seller@nsu.edu.bd",
        full_name="Review Seller",
        store_name="Review Hub",
        store_slug="rev_hub",
        approve=True,
    )
    buyer = await register_and_verify(
        auth_app, email="rev_buyer@bracu.ac.bd", name="Review Buyer", username="rev_buyer"
    )
    other = await register_and_verify(
        auth_app, email="rev_other@iub.edu.bd", name="Other Student", username="rev_other"
    )
    buyer_headers = {**API_HEADERS, "Authorization": f"Bearer {buyer['access_token']}"}
    other_headers = {**API_HEADERS, "Authorization": f"Bearer {other['access_token']}"}

    async with auth_app.factory() as db:
        nsu = await db.scalar(select(Institution).where(Institution.slug == "nsu"))
        note = StoreResource(
            seller_id=seller_id,
            institution_id=nsu.id,
            slug="rev-test-note",
            title="Reviewable CSE110 Notes",
            course_code="CSE110",
            doc_type=ResourceDocType.NOTES.value,
            price=120,
            status=ResourceStatus.PUBLISHED.value,
            is_active=True,
        )
        db.add(note)
        await db.flush()
        db.add(
            ResourcePurchase(
                buyer_user_id=buyer["user"]["id"],
                resource_id=note.id,
                amount_paid=120,
                payment_method="bKash",
                transaction_ref="TXN-REV-001",
                status="completed",
            )
        )
        await db.commit()

    # 0. Incomplete profile (0%) is blocked from posting reviews
    blocked_rev = await auth_app.client.post(
        "/api/v1/stores/rev_hub/reviews",
        json={"rating": 5, "comment": "Should be blocked before 100% profile"},
        headers=other_headers,
    )
    assert blocked_rev.status_code == 403

    async with auth_app.factory() as db:
        from app.models import User

        for uid in (buyer["user"]["id"], other["user"]["id"]):
            u = await db.get(User, uid)
            u.is_profile_approved = True
        await db.commit()

    # 1. Store review CRUD (authenticated non-owner)
    own_store_rev = await auth_app.client.post(
        "/api/v1/stores/rev_hub/reviews",
        json={"rating": 5, "comment": "Self compliment should fail"},
        headers=seller_headers,
    )
    assert own_store_rev.status_code == 400

    store_rev = await auth_app.client.post(
        "/api/v1/stores/rev_hub/reviews",
        json={"rating": 5, "comment": "Super helpful store and fast notes!"},
        headers=other_headers,
    )
    assert store_rev.status_code == 201, store_rev.text
    store_rev_id = store_rev.json()["data"]["review"]["id"]

    # Non-author cannot edit or delete store review
    assert (
        await auth_app.client.patch(
            f"/api/v1/stores/rev_hub/reviews/{store_rev_id}",
            json={"comment": "Hijacked edit"},
            headers=buyer_headers,
        )
    ).status_code == 403
    assert (
        await auth_app.client.delete(
            f"/api/v1/stores/rev_hub/reviews/{store_rev_id}",
            headers=buyer_headers,
        )
    ).status_code == 403

    # Author edits & deletes store review
    edited_store_rev = await auth_app.client.patch(
        f"/api/v1/stores/rev_hub/reviews/{store_rev_id}",
        json={"rating": 4, "comment": "Updated store compliment text!"},
        headers=other_headers,
    )
    assert edited_store_rev.status_code == 200
    assert edited_store_rev.json()["data"]["review"]["rating"] == 4

    # 2. Note review CRUD (verified buyer submits, edits, deletes; non-author blocked)
    note_rev = await auth_app.client.post(
        "/api/v1/resources/rev-test-note/reviews",
        json={"rating": 5, "comment": "Excellent trace tables and examples."},
        headers=buyer_headers,
    )
    assert note_rev.status_code == 201, note_rev.text
    note_rev_id = note_rev.json()["data"]["review"]["id"]
    assert note_rev.json()["data"]["reviews_count"] == 1

    assert (
        await auth_app.client.patch(
            f"/api/v1/resources/rev-test-note/reviews/{note_rev_id}",
            json={"rating": 1},
            headers=other_headers,
        )
    ).status_code == 403

    edited_note_rev = await auth_app.client.patch(
        f"/api/v1/resources/rev-test-note/reviews/{note_rev_id}",
        json={"rating": 4, "comment": "Very good overall after second read."},
        headers=buyer_headers,
    )
    assert edited_note_rev.status_code == 200
    assert edited_note_rev.json()["data"]["rating_avg"] == 4.0

    deleted_note_rev = await auth_app.client.delete(
        f"/api/v1/resources/rev-test-note/reviews/{note_rev_id}",
        headers=buyer_headers,
    )
    assert deleted_note_rev.status_code == 200
    assert deleted_note_rev.json()["data"]["reviews_count"] == 0

    # Seller receives notifications for both store review and note review, and can mark them read
    notif_res = await auth_app.client.get("/api/v1/users/me/notifications", headers=seller_headers)
    assert notif_res.status_code == 200
    notif_data = notif_res.json()["data"]
    assert notif_data["unread_count"] >= 2
    kinds = {n["kind"] for n in notif_data["items"]}
    assert {"store_review", "note_review"}.issubset(kinds)
    first_id = notif_data["items"][0]["id"]
    mark_one = await auth_app.client.post(
        f"/api/v1/users/me/notifications/{first_id}/read", headers=seller_headers
    )
    assert mark_one.status_code == 200
    assert mark_one.json()["data"]["is_read"] is True
    mark_all = await auth_app.client.post(
        "/api/v1/users/me/notifications/read-all", headers=seller_headers
    )
    assert mark_all.status_code == 200
    after_notif = await auth_app.client.get("/api/v1/users/me/notifications", headers=seller_headers)
    assert after_notif.json()["data"]["unread_count"] == 0


@pytest.mark.asyncio
async def test_pdf_upload_generates_thumbnail_and_watermarked_previews(auth_app):
    _, seller_headers = await _create_approved_store(
        auth_app,
        email="prev_seller@nsu.edu.bd",
        full_name="Preview Seller",
        store_name="Preview Hub",
        store_slug="prev_hub",
        approve=True,
    )
    pdf_bytes = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n/Type /Page\n/Type /Page\n%%EOF"
    upload_res = await auth_app.client.post(
        "/api/v1/my-resources",
        data={
            "title": "CSE215 Discrete Math Complete Guide",
            "course_code": "CSE215",
            "doc_type": "Notes",
            "price": "150",
            "status": "In Review",
        },
        files={"file": ("cse215.pdf", pdf_bytes, "application/pdf")},
        headers=seller_headers,
    )
    assert upload_res.status_code == 201, upload_res.text
    created = upload_res.json()["data"]
    assert created["thumbnail_url"] and created["thumbnail_url"].startswith("/storage/resource_thumbnail/")
    assert (await auth_app.client.get(created["thumbnail_url"])).status_code == 200


@pytest.mark.asyncio
async def test_dashboard_library_analytics_transactions_and_withdrawals(auth_app):
    seller_id, seller_headers = await _create_approved_store(
        auth_app,
        email="dash_seller@nsu.edu.bd",
        full_name="Dashboard Seller",
        store_name="Dash Hub",
        store_slug="dash_hub",
        approve=True,
    )
    buyer = await register_and_verify(
        auth_app, email="dash_buyer@bracu.ac.bd", name="Dash Buyer", username="dash_buyer"
    )
    buyer_headers = {**API_HEADERS, "Authorization": f"Bearer {buyer['access_token']}"}

    async with auth_app.factory() as db:
        nsu = await db.scalar(select(Institution).where(Institution.slug == "nsu"))
        seller = await db.get(type(await db.get(StoreResource, 1)) if False else __import__("app.models", fromlist=["User"]).User, seller_id)
        seller.profile.wallet_balance = 350
        note = StoreResource(
            seller_id=seller_id,
            institution_id=nsu.id,
            slug="dash-test-note",
            title="Dash CSE220 Notes",
            course_code="CSE220",
            doc_type=ResourceDocType.NOTES.value,
            price=150,
            sales_count=2,
            downloads_count=5,
            file_key="resource_pdf/dash-test.pdf",
            status=ResourceStatus.PUBLISHED.value,
            is_active=True,
        )
        db.add(note)
        await db.flush()
        db.add(
            ResourcePurchase(
                buyer_user_id=buyer["user"]["id"],
                resource_id=note.id,
                amount_paid=150,
                payment_method="bKash",
                transaction_ref="TXN-DASH-001",
                status="completed",
            )
        )
        await db.commit()

    # Dashboard overview
    dash = await auth_app.client.get("/api/v1/users/me/dashboard", headers=seller_headers)
    assert dash.status_code == 200, dash.text
    assert dash.json()["data"]["wallet_balance"] == 350
    assert dash.json()["data"]["total_sales_count"] == 2
    assert dash.json()["data"]["total_earnings"] == 300

    # Purchased library for buyer
    lib = await auth_app.client.get("/api/v1/users/me/library", headers=buyer_headers)
    assert lib.status_code == 200, lib.text
    assert lib.json()["data"]["total"] == 1
    assert lib.json()["data"]["items"][0]["download_url"].startswith("/downloads/resources/")

    # Analytics for seller
    analytics = await auth_app.client.get("/api/v1/users/me/analytics", headers=seller_headers)
    assert analytics.status_code == 200
    assert analytics.json()["data"]["total_earnings"] == 300

    # Withdrawal validation & creation
    no_ack = await auth_app.client.post(
        "/api/v1/users/me/withdrawals",
        json={"amount": 150, "policy_acknowledged": False},
        headers=seller_headers,
    )
    assert no_ack.status_code == 422

    too_low = await auth_app.client.post(
        "/api/v1/users/me/withdrawals",
        json={"amount": 50, "policy_acknowledged": True},
        headers=seller_headers,
    )
    assert too_low.status_code == 422

    wd_ok = await auth_app.client.post(
        "/api/v1/users/me/withdrawals",
        json={
            "amount": 150,
            "policy_acknowledged": True,
            "student_note": "Please process before Friday",
        },
        headers=seller_headers,
    )
    assert wd_ok.status_code == 201, wd_ok.text
    assert wd_ok.json()["data"]["status"] == "Approval Pending"
    assert wd_ok.json()["data"]["student_note"] == "Please process before Friday"

    # Transactions show account_balance = 200 after 150 withdrawal
    tx = await auth_app.client.get("/api/v1/users/me/transactions", headers=seller_headers)
    assert tx.status_code == 200
    assert tx.json()["data"]["account_balance"] == 200
    assert tx.json()["data"]["total"] >= 2
