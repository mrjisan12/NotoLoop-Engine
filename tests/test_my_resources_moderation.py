from sqlalchemy import select
from test_admin import moderator, post, role_id
from test_auth import API_HEADERS, register_and_verify
from test_stores_api import _create_approved_store

from app.core.config import settings
from app.models import DocumentType, Permission, ResourcePurchase, StoreResource


def _sample_pdf(pages: int = 2, label: str = "NotoLoop Sample") -> bytes:
    page_objs = "\n".join(
        f"{idx + 1} 0 obj\n<< /Type /Page /Parent 100 0 R >>\nendobj"
        for idx in range(pages)
    )
    return (
        f"%PDF-1.4\n% {label}\n"
        f"{page_objs}\n"
        "%%EOF\n"
    ).encode("utf-8")


async def _admin_api_token(auth_app, identifier: str = "admin", password: str = "Local-test-admin-123") -> dict:
    res = await auth_app.client.post(
        "/api/v1/auth/staff-login",
        json={"identifier": identifier, "password": password},
        headers=API_HEADERS,
    )
    assert res.status_code == 200, res.text
    token = res.json()["data"]["access_token"]
    return {**API_HEADERS, "Authorization": f"Bearer {token}"}


async def test_creator_upload_edit_download_moderation_and_delete_flow(auth_app, monkeypatch):
    seller_id, seller_headers = await _create_approved_store(
        auth_app,
        email="creator_flow@nsu.edu.bd",
        full_name="Sarah Tasnim",
        store_name="Sarah's Study Hub",
        store_slug="sarah_creator",
        approve=True,
    )
    other_auth = await register_and_verify(
        auth_app,
        email="other_creator@bracu.ac.bd",
        name="Tanvir Hasan",
        username="tanvir_creator",
    )
    other_headers = {**API_HEADERS, "Authorization": f"Bearer {other_auth['access_token']}"}
    admin_headers = await _admin_api_token(auth_app)

    # 1. Auth guards
    assert (await auth_app.client.get("/api/v1/my-resources", headers=API_HEADERS)).status_code == 401
    assert (
        await auth_app.client.get("/api/v1/admin/moderation/queue", headers=seller_headers)
    ).status_code == 401
    student_admin_login = await auth_app.client.post(
        "/api/v1/auth/staff-login",
        json={"identifier": "other_creator@bracu.ac.bd", "password": "Student-password-123"},
        headers=API_HEADERS,
    )
    assert student_admin_login.status_code == 401

    # 2. Invalid upload validations (missing file, spoofed PDF, bad doc_type, oversized)
    no_file = await auth_app.client.post(
        "/api/v1/my-resources",
        data={"title": "No File Note", "doc_type": "Notes", "price": "100"},
        headers=seller_headers,
    )
    assert no_file.status_code == 422

    fake_pdf = await auth_app.client.post(
        "/api/v1/my-resources",
        data={"title": "Fake PDF Note", "doc_type": "Notes", "price": "100"},
        files={"file": ("fake.pdf", b"NOT A REAL PDF FILE", "application/pdf")},
        headers=seller_headers,
    )
    assert fake_pdf.status_code == 422

    bad_doc_type = await auth_app.client.post(
        "/api/v1/my-resources",
        data={"title": "Invalid DocType Note", "doc_type": "SecretUnlistedType", "price": "100"},
        files={"file": ("notes.pdf", _sample_pdf(), "application/pdf")},
        headers=seller_headers,
    )
    assert bad_doc_type.status_code == 422

    # Inactive DocumentType cannot be chosen either
    async with auth_app.factory() as db:
        db.add(DocumentType(slug="inactive_type", name="Inactive Type", is_active=False))
        await db.commit()
    inactive_doc_type = await auth_app.client.post(
        "/api/v1/my-resources",
        data={"title": "Inactive DocType Note", "doc_type": "Inactive Type", "price": "100"},
        files={"file": ("notes.pdf", _sample_pdf(), "application/pdf")},
        headers=seller_headers,
    )
    assert inactive_doc_type.status_code == 422

    monkeypatch.setattr(settings, "RESOURCE_PDF_MAX_BYTES", 500)
    oversized = await auth_app.client.post(
        "/api/v1/my-resources",
        data={"title": "Too Large Note", "doc_type": "Notes", "price": "100"},
        files={"file": ("big.pdf", _sample_pdf() + b"x" * 600, "application/pdf")},
        headers=seller_headers,
    )
    assert oversized.status_code == 413
    monkeypatch.undo()

    # Cannot bypass moderation by passing status=published at upload time
    bypass_pub = await auth_app.client.post(
        "/api/v1/my-resources",
        data={"title": "Bypass Note", "doc_type": "Notes", "price": "100", "status": "published"},
        files={"file": ("bypass.pdf", _sample_pdf(), "application/pdf")},
        headers=seller_headers,
    )
    assert bypass_pub.status_code == 422

    # 3. Valid PDF upload defaults to in_review (moderation_score=50)
    upload_res = await auth_app.client.post(
        "/api/v1/my-resources",
        data={
            "title": "NSU CSE110 Recursion Master Pack",
            "doc_type": "notes",
            "course_code": "CSE110",
            "course_name": "Programming Language I",
            "price": "120",
            "original_price": "180",
            "university": "nsu",
            "level": "university",
            "whats_included": '["Dry run tables", "Past quiz solutions"]',
        },
        files={"file": ("CSE110 Recursion v1.pdf", _sample_pdf(pages=3, label="v1"), "application/pdf")},
        headers=seller_headers,
    )
    assert upload_res.status_code == 201, upload_res.text
    note = upload_res.json()["data"]
    note_id = note["id"]
    assert note["status"] == "in_review"
    assert note["status_label"] == "In Review"
    assert note["moderation_score"] == 50
    assert note["doc_type"] == "Notes"
    assert note["page_count"] == 3
    assert note["whats_included"] == ["Dry run tables", "Past quiz solutions"]

    # Master PDF folder must NOT be publicly mounted
    async with auth_app.factory() as db:
        db_res = await db.get(StoreResource, note_id)
        old_key = db_res.file_key
    assert (await auth_app.client.get(f"/storage/{old_key}")).status_code == 404

    # 4. Creator cannot self-publish before admin approval, and another user cannot touch it
    self_pub = await auth_app.client.patch(
        f"/api/v1/my-resources/{note_id}",
        json={"status": "Published"},
        headers=seller_headers,
    )
    assert self_pub.status_code == 403

    other_patch = await auth_app.client.patch(
        f"/api/v1/my-resources/{note_id}",
        json={"title": "Hijacked"},
        headers=other_headers,
    )
    assert other_patch.status_code == 403

    # 5. Admin inspects queue -> rejects without reason fails 422 -> rejects with reason succeeds
    queue_res = await auth_app.client.get(
        "/api/v1/admin/moderation/queue", headers=admin_headers
    )
    assert queue_res.status_code == 200, queue_res.text
    q_data = queue_res.json()["data"]
    assert q_data["total"] == 1
    assert q_data["items"][0]["id"] == note_id
    assert q_data["items"][0]["seller"]["username"] == "sarah_creator"

    bad_reject = await auth_app.client.post(
        f"/api/v1/admin/moderation/{note_id}/decision",
        json={"decision": "reject"},
        headers=admin_headers,
    )
    assert bad_reject.status_code == 422

    reject_res = await auth_app.client.post(
        f"/api/v1/admin/moderation/{note_id}/decision",
        json={
            "decision": "reject",
            "reason": "Missing trace table solutions on final pages.",
        },
        headers=admin_headers,
    )
    assert reject_res.status_code == 200, reject_res.text
    assert reject_res.json()["data"]["status"] == "rejected"
    assert reject_res.json()["data"]["moderation_score"] == 25

    # 6. Creator replaces master PDF & updates price -> auto-resubmits to in_review & deletes old PDF
    replace_res = await auth_app.client.patch(
        f"/api/v1/my-resources/{note_id}",
        data={"title": "NSU CSE110 Recursion Master Pack (Fixed)", "price": "150"},
        files={"file": ("CSE110 Recursion v2.pdf", _sample_pdf(pages=5, label="v2"), "application/pdf")},
        headers=seller_headers,
    )
    assert replace_res.status_code == 200, replace_res.text
    updated_note = replace_res.json()["data"]
    assert updated_note["status"] == "in_review"
    assert updated_note["rejection_reason"] is None
    assert updated_note["price"] == 150
    assert updated_note["page_count"] == 5

    storage = auth_app.app.state.file_storage
    assert not storage.path(old_key).exists()
    async with auth_app.factory() as db:
        new_key = (await db.get(StoreResource, note_id)).file_key
    assert new_key != old_key and storage.path(new_key).is_file()

    # 7. Admin approves as Published -> visible in public catalog!
    approve_res = await auth_app.client.post(
        f"/api/v1/admin/moderation/{note_id}/decision",
        json={"decision": "approve", "target_status": "published"},
        headers=admin_headers,
    )
    assert approve_res.status_code == 200, approve_res.text
    assert approve_res.json()["data"]["status"] == "published"
    assert approve_res.json()["data"]["moderation_score"] == 100

    public_cat = await auth_app.client.get("/api/v1/resources", headers=API_HEADERS)
    assert public_cat.json()["data"]["total"] == 1

    # 8. Creator toggles Published -> Unlisted via JSON PATCH -> disappears from public catalog
    pause_res = await auth_app.client.patch(
        f"/api/v1/my-resources/{note_id}",
        json={"status": "Unlisted"},
        headers=seller_headers,
    )
    assert pause_res.status_code == 200
    assert pause_res.json()["data"]["status"] == "unlisted"
    assert pause_res.json()["data"]["moderation_score"] == 75
    assert (await auth_app.client.get("/api/v1/resources", headers=API_HEADERS)).json()["data"]["total"] == 0

    resume_res = await auth_app.client.patch(
        f"/api/v1/my-resources/{note_id}",
        json={"status": "Published"},
        headers=seller_headers,
    )
    assert resume_res.json()["data"]["status"] == "published"

    # 9. Signed download URL works for creator & rejects tampered token
    dl_meta = await auth_app.client.get(
        f"/api/v1/my-resources/{note_id}/download", headers=seller_headers
    )
    assert dl_meta.status_code == 200, dl_meta.text
    signed_url = dl_meta.json()["data"]["download_url"]
    dl_file = await auth_app.client.get(signed_url)
    assert dl_file.status_code == 200
    assert dl_file.headers["content-type"] == "application/pdf"
    assert b"v2" in dl_file.content

    assert (await auth_app.client.get("/downloads/resources/tampered.token.value")).status_code == 401

    # 10. Listing & summary counts
    my_list = await auth_app.client.get("/api/v1/my-resources", headers=seller_headers)
    assert my_list.status_code == 200
    assert my_list.json()["data"]["summary"]["published_count"] == 1

    # 11. Hard-delete vs Soft-delete
    # Create a second Draft note (never purchased) -> DELETE hard-deletes DB row + file
    draft_up = await auth_app.client.post(
        "/api/v1/my-resources",
        data={"title": "Disposable Draft", "doc_type": "Study Guide", "price": "50", "status": "draft"},
        files={"file": ("draft.pdf", _sample_pdf(), "application/pdf")},
        headers=seller_headers,
    )
    assert draft_up.status_code == 201
    draft_id = draft_up.json()["data"]["id"]
    async with auth_app.factory() as db:
        draft_key = (await db.get(StoreResource, draft_id)).file_key
    del_draft = await auth_app.client.delete(
        f"/api/v1/my-resources/{draft_id}", headers=seller_headers
    )
    assert del_draft.status_code == 200
    assert del_draft.json()["data"]["deletion_mode"] == "deleted"
    assert not storage.path(draft_key).exists()
    async with auth_app.factory() as db:
        assert await db.get(StoreResource, draft_id) is None

    # Mark first note as purchased -> DELETE performs soft-delete keeping DB row & PDF
    async with auth_app.factory() as db:
        db.add(
            ResourcePurchase(
                buyer_user_id=other_auth["user"]["id"],
                resource_id=note_id,
                amount_paid=150,
                payment_method="bKash",
                transaction_ref="TXN-SOFTDEL-1",
                status="completed",
            )
        )
        await db.commit()

    del_purchased = await auth_app.client.delete(
        f"/api/v1/my-resources/{note_id}", headers=seller_headers
    )
    assert del_purchased.status_code == 200
    assert del_purchased.json()["data"]["deletion_mode"] == "soft_deleted"
    assert storage.path(new_key).is_file()
    assert (await auth_app.client.get("/api/v1/resources", headers=API_HEADERS)).json()["data"]["total"] == 0
    assert (await auth_app.client.get("/api/v1/my-resources", headers=seller_headers)).json()["data"]["total"] == 0
    async with auth_app.factory() as db:
        soft_row = await db.get(StoreResource, note_id)
        assert soft_row is not None and soft_row.deleted_at is not None


async def test_moderation_api_respects_rbac_permissions_and_approve_unlisted(auth_app):
    await moderator(auth_app)
    mod_headers = await _admin_api_token(auth_app, "moderator", "Moderator-password-123")
    admin_headers = await _admin_api_token(auth_app)

    _, seller_headers = await _create_approved_store(
        auth_app,
        email="rbac_creator@nsu.edu.bd",
        store_slug="rbac_store",
        approve=True,
    )
    up = await auth_app.client.post(
        "/api/v1/my-resources",
        data={"title": "RBAC Checked Note", "doc_type": "Formula Sheet", "price": "80"},
        files={"file": ("formula.pdf", _sample_pdf(), "application/pdf")},
        headers=seller_headers,
    )
    note_id = up.json()["data"]["id"]

    # Moderator without moderation:read / moderation:update gets 403
    assert (
        await auth_app.client.get("/api/v1/admin/moderation/queue", headers=mod_headers)
    ).status_code == 403
    assert (
        await auth_app.client.post(
            f"/api/v1/admin/moderation/{note_id}/decision",
            json={"decision": "approve", "target_status": "unlisted"},
            headers=mod_headers,
        )
    ).status_code == 403

    # Grant moderation:read & moderation:update to moderator via admin UI role edit -> now works!
    from test_admin import login as web_admin_login

    await web_admin_login(auth_app)
    async with auth_app.factory() as db:
        perm_ids = list(
            (
                await db.scalars(
                    select(Permission.id).where(
                        Permission.name.in_(["moderation:read", "moderation:update", "users:read"])
                    )
                )
            ).all()
        )
    mod_role_id = await role_id(auth_app, "moderator")
    assert (
        await post(
            auth_app,
            f"/admin/roles/{mod_role_id}/edit",
            {
                "display_name": "Moderator",
                "is_active": "1",
                "permission_ids": [str(pid) for pid in perm_ids],
            },
        )
    ).status_code == 303

    q = await auth_app.client.get("/api/v1/admin/moderation/queue", headers=mod_headers)
    assert q.status_code == 200 and q.json()["data"]["total"] == 1

    # Approve directly to Unlisted (score = 75)
    dec = await auth_app.client.post(
        f"/api/v1/admin/moderation/{note_id}/decision",
        json={"decision": "approve", "target_status": "unlisted"},
        headers=mod_headers,
    )
    assert dec.status_code == 200
    assert dec.json()["data"]["status"] == "unlisted"
    assert dec.json()["data"]["moderation_score"] == 75
    assert admin_headers  # super_admin verified above
