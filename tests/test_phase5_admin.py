import re

import pytest
from sqlalchemy import select
from test_auth import API_HEADERS, admin_login, register_and_verify
from test_profile_photos import image_bytes
from test_stores_api import _create_approved_store

from app.models import (
    Institution,
    ResourceDocType,
    ResourceStatus,
    StoreResource,
    StoreReview,
    User,
    WithdrawalRequest,
    WithdrawalStatus,
)
from app.permissions.catalog import discover_permissions


def _csrf(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


@pytest.mark.asyncio
async def test_phase5_admin_permissions_discovered(auth_app):
    names = discover_permissions(auth_app.app)
    for perm in (
        "notes:read",
        "notes:update",
        "stores:read",
        "stores:update",
        "reviews:read",
        "reviews:update",
        "withdrawals:read",
        "withdrawals:update",
    ):
        assert perm in names


@pytest.mark.asyncio
async def test_admin_notes_stores_reviews_and_withdrawals_workflows(auth_app):
    seller_id, seller_headers = await _create_approved_store(
        auth_app,
        email="adm_seller@nsu.edu.bd",
        full_name="Admin Test Seller",
        store_name="Admin Test Hub",
        store_slug="adm_hub",
        approve=True,
    )
    buyer = await register_and_verify(
        auth_app, email="adm_buyer@bracu.ac.bd", name="Admin Buyer", username="adm_buyer"
    )

    async with auth_app.factory() as db:
        nsu = await db.scalar(select(Institution).where(Institution.slug == "nsu"))
        seller = await db.get(User, seller_id)
        seller.profile.wallet_balance = 500
        note = StoreResource(
            seller_id=seller_id,
            institution_id=nsu.id,
            slug="adm-mod-note",
            title="Admin Moderated Note",
            course_code="CSE110",
            doc_type=ResourceDocType.NOTES.value,
            price=100,
            status=ResourceStatus.IN_REVIEW.value,
            is_active=True,
        )
        db.add(note)
        await db.flush()
        review = StoreReview(
            store_owner_id=seller_id,
            reviewer_user_id=buyer["user"]["id"],
            resource_id=note.id,
            reviewer_name=buyer["user"]["full_name"],
            resource_title=note.title,
            rating=5,
            comment="Great admin test note!",
            is_verified_purchase=True,
            is_active=True,
        )
        db.add(review)
        await db.commit()
        note_id = note.id
        review_id = review.id

    # Student raises a withdrawal request
    wd_res = await auth_app.client.post(
        "/api/v1/users/me/withdrawals",
        json={
            "amount": 200,
            "policy_acknowledged": True,
            "student_note": "Urgent payout for semester fee",
        },
        headers=seller_headers,
    )
    assert wd_res.status_code == 201, wd_res.text
    wd_id = wd_res.json()["data"]["id"]

    await admin_login(auth_app)

    # 1. Admin Notes list + Note Detail Review page + PDF download + moderation
    notes_page = await auth_app.client.get("/admin/notes")
    assert notes_page.status_code == 200
    assert "Admin Moderated Note" in notes_page.text

    note_detail_page = await auth_app.client.get(f"/admin/notes/{note_id}")
    assert note_detail_page.status_code == 200
    assert "Moderation decision" in note_detail_page.text

    csrf = _csrf(note_detail_page.text)
    dec_res = await auth_app.client.post(
        f"/admin/notes/{note_id}/decision",
        data={"csrf_token": csrf, "action": "approve", "return_to": "detail"},
        headers={"Origin": "http://testserver"},
    )
    assert dec_res.status_code == 303
    async with auth_app.factory() as db:
        assert (await db.get(StoreResource, note_id)).status == ResourceStatus.PUBLISHED.value

    # 2. Admin Stores visibility toggle
    stores_page = await auth_app.client.get("/admin/stores")
    assert stores_page.status_code == 200
    assert "Admin Test Hub" in stores_page.text
    toggle_store = await auth_app.client.post(
        f"/admin/stores/{seller_id}/toggle-visibility",
        data={"csrf_token": _csrf(stores_page.text)},
        headers={"Origin": "http://testserver"},
    )
    assert toggle_store.status_code == 303
    assert (await auth_app.client.get("/api/v1/stores/adm_hub", headers=API_HEADERS)).status_code == 404

    # 3. Admin Reviews toggle
    reviews_page = await auth_app.client.get("/admin/reviews/notes")
    assert reviews_page.status_code == 200
    assert "Great admin test note!" in reviews_page.text
    toggle_rev = await auth_app.client.post(
        f"/admin/reviews/{review_id}/toggle",
        data={"csrf_token": _csrf(reviews_page.text)},
        headers={"Origin": "http://testserver"},
    )
    assert toggle_rev.status_code == 303
    async with auth_app.factory() as db:
        assert (await db.get(StoreReview, review_id)).is_active is False

    # 4. Admin Withdrawals list + detail page + proof invoice upload
    wd_page = await auth_app.client.get("/admin/withdrawals")
    assert wd_page.status_code == 200
    assert "Urgent payout for semester fee" in wd_page.text
    assert f"/admin/withdrawals/{wd_id}" in wd_page.text

    wd_detail = await auth_app.client.get(f"/admin/withdrawals/{wd_id}")
    assert wd_detail.status_code == 200
    assert "Urgent payout for semester fee" in wd_detail.text

    upd_wd = await auth_app.client.post(
        f"/admin/withdrawals/{wd_id}/update",
        data={
            "csrf_token": _csrf(wd_detail.text),
            "status": WithdrawalStatus.COMPLETE.value,
            "admin_note": "Transferred via bKash",
        },
        files={"proof": ("invoice.png", image_bytes("PNG"), "image/png")},
        headers={"Origin": "http://testserver"},
    )
    assert upd_wd.status_code == 303
    assert upd_wd.headers["location"].endswith(f"/admin/withdrawals/{wd_id}")

    async with auth_app.factory() as db:
        wd_row = await db.get(WithdrawalRequest, wd_id)
        assert wd_row.status == WithdrawalStatus.COMPLETE.value
        assert wd_row.proof_image_key and wd_row.proof_image_key.startswith("withdrawal_proof/")

    # Student sees proof URL & Complete status via API
    student_wd = await auth_app.client.get("/api/v1/users/me/withdrawals", headers=seller_headers)
    assert student_wd.status_code == 200
    item = student_wd.json()["data"]["items"][0]
    assert item["status"] == "Complete"
    assert item["proof_image_url"] and item["proof_image_url"].startswith("/storage/withdrawal_proof/")
    assert (await auth_app.client.get(item["proof_image_url"])).status_code == 200
