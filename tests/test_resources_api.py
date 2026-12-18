import json

from sqlalchemy import select
from test_auth import API_HEADERS, register_and_verify
from test_stores_api import _create_approved_store

from app.models import (
    Institution,
    ResourceDocType,
    ResourcePurchase,
    ResourceStatus,
    StoreResource,
    StudyLevel,
    Subject,
    User,
    UserStatus,
)


async def _seed_catalog_fixtures(auth_app):
    seller1_id, seller1_headers = await _create_approved_store(
        auth_app,
        email="sarah_catalog@nsu.edu.bd",
        full_name="Sarah Tasnim",
        store_name="Sarah's Study Hub",
        store_slug="sarah_cat",
        approve=True,
    )
    seller2_id, seller2_headers = await _create_approved_store(
        auth_app,
        email="alevel_catalog@alevel.edu.bd",
        full_name="Zarif Ahmed",
        store_name="A-Level Vault",
        store_slug="alevel_cat",
        approve=True,
    )
    draft_seller_id, draft_headers = await _create_approved_store(
        auth_app,
        email="unapproved_cat@nsu.edu.bd",
        full_name="Pending Seller",
        store_name="Pending Hub",
        store_slug="pending_cat",
        approve=False,
    )
    unpub_res = await auth_app.client.patch(
        "/api/v1/users/me/store/visibility",
        json={"is_store_published": False},
        headers=draft_headers,
    )
    assert unpub_res.status_code == 200, unpub_res.text

    buyer_auth = await register_and_verify(
        auth_app,
        email="verified_buyer@bracu.ac.bd",
        name="Tanvir Hasan",
        username="tanvir_buyer",
    )
    other_student_auth = await register_and_verify(
        auth_app,
        email="non_buyer@iub.edu.bd",
        name="Nusrat Jahan",
        username="nusrat_iub",
    )

    async with auth_app.factory() as db:
        nsu = await db.scalar(select(Institution).where(Institution.slug == "nsu"))
        brac = await db.scalar(select(Institution).where(Institution.slug == "brac"))
        uni_level = await db.scalar(select(StudyLevel).where(StudyLevel.code == "university"))
        alevel = await db.scalar(select(StudyLevel).where(StudyLevel.code == "alevel"))
        assert nsu is not None and brac is not None
        assert uni_level is not None and alevel is not None

        async def _get_or_create_subject(subj_name: str) -> Subject:
            existing_subj = await db.scalar(select(Subject).where(Subject.name == subj_name))
            if existing_subj is not None:
                return existing_subj
            created = Subject(name=subj_name, is_active=True)
            db.add(created)
            await db.flush()
            return created

        cse_subj = await _get_or_create_subject("CSE")
        phy_subj = await _get_or_create_subject("Physics")
        bba_subj = await _get_or_create_subject("BBA")

        res_cse110 = StoreResource(
            seller_id=seller1_id,
            institution_id=nsu.id,
            subject_id=cse_subj.id,
            study_level_id=uni_level.id,
            slug="nsu-cse110-complete-notes",
            title="NSU CSE110 Complete Notes",
            course_code="CSE110",
            course_name="Programming Language I",
            department="Computer Science & Engineering",
            doc_type=ResourceDocType.NOTES.value,
            description="Full Python & Java trace tables and midterm prep.",
            price=99,
            original_price=150,
            page_count=87,
            format="PDF",
            language="English",
            semester="Spring 2026",
            whats_included=json.dumps(
                [
                    "Lecture notes covering Chapters 1 to 10",
                    "50+ solved practice questions",
                ]
            ),
            preview_pages=json.dumps(
                [
                    "https://cdn.example.com/previews/cse110-p1.png",
                    "https://cdn.example.com/previews/cse110-p2.png",
                ]
            ),
            thumbnail_key="https://cdn.example.com/thumbs/cse110.png",
            status=ResourceStatus.PUBLISHED.value,
            is_trending=True,
            is_featured=True,
            sales_count=234,
            downloads_count=312,
            rating_avg=4.9,
            reviews_count=2,
        )
        res_cse220 = StoreResource(
            seller_id=seller1_id,
            institution_id=brac.id,
            subject_id=cse_subj.id,
            study_level_id=None,  # falls back cleanly to BRAC's university level
            slug="bracu-cse220-question-bank",
            title="BRACU CSE220 Question Bank",
            course_code="CSE220",
            course_name="Data Structures",
            department="CSE",
            doc_type=ResourceDocType.QUESTION_BANK.value,
            description="Trees, graphs, and past exam banks.",
            price=180,
            page_count=45,
            thumbnail_key="https://cdn.example.com/thumbs/cse220.png",
            status=ResourceStatus.PUBLISHED.value,
            is_trending=False,
            is_featured=True,
            sales_count=120,
            downloads_count=150,
            rating_avg=4.5,
            reviews_count=1,
        )
        res_alevel_phy = StoreResource(
            seller_id=seller2_id,
            institution_id=None,
            subject_id=phy_subj.id,
            study_level_id=alevel.id,
            slug="a-level-physics-formula-sheet",
            title="A-Level Physics Formula Sheet",
            course_code="PHY9702",
            course_name="CAIE Physics",
            department="Physics",
            doc_type=ResourceDocType.FORMULA_SHEET.value,
            description="Condensed Mechanics, Waves, and Nuclear Physics sheet.",
            price=79,
            original_price=120,
            page_count=16,
            thumbnail_key="https://cdn.example.com/thumbs/phy.png",
            status=ResourceStatus.PUBLISHED.value,
            is_trending=True,
            is_featured=False,
            sales_count=280,
            downloads_count=390,
            rating_avg=4.8,
            reviews_count=3,
        )
        res_draft = StoreResource(
            seller_id=seller1_id,
            institution_id=nsu.id,
            subject_id=bba_subj.id,
            study_level_id=uni_level.id,
            slug="nsu-bba-hidden-draft",
            title="NSU BBA Unpublished Draft",
            course_code="ACT201",
            doc_type=ResourceDocType.STUDY_GUIDE.value,
            price=50,
            status=ResourceStatus.DRAFT.value,
        )
        res_unapproved_seller = StoreResource(
            seller_id=draft_seller_id,
            institution_id=nsu.id,
            subject_id=bba_subj.id,
            study_level_id=uni_level.id,
            slug="unapproved-store-note",
            title="Unapproved Store Note",
            course_code="FIN254",
            doc_type=ResourceDocType.NOTES.value,
            price=60,
            status=ResourceStatus.PUBLISHED.value,
        )
        db.add_all(
            [res_cse110, res_cse220, res_alevel_phy, res_draft, res_unapproved_seller]
        )
        await db.flush()

        # Verified completed purchase for buyer on res_cse110, pending purchase on res_cse220
        db.add_all(
            [
                ResourcePurchase(
                    buyer_user_id=buyer_auth["user"]["id"],
                    resource_id=res_cse110.id,
                    amount_paid=99,
                    payment_method="bKash",
                    transaction_ref="TXN-VERIFIED-1001",
                    status="completed",
                ),
                ResourcePurchase(
                    buyer_user_id=buyer_auth["user"]["id"],
                    resource_id=res_cse220.id,
                    amount_paid=180,
                    payment_method="Nagad",
                    transaction_ref="TXN-PENDING-1002",
                    status="pending",
                ),
            ]
        )
        await db.commit()

    return {
        "seller1_id": seller1_id,
        "seller1_headers": seller1_headers,
        "buyer_headers": {
            **API_HEADERS,
            "Authorization": f"Bearer {buyer_auth['access_token']}",
        },
        "other_headers": {
            **API_HEADERS,
            "Authorization": f"Bearer {other_student_auth['access_token']}",
        },
    }


async def test_resources_require_api_token_and_handle_empty_catalog(auth_app):
    no_token = await auth_app.client.get("/api/v1/resources")
    assert no_token.status_code == 401

    empty_catalog = await auth_app.client.get("/api/v1/resources", headers=API_HEADERS)
    assert empty_catalog.status_code == 200
    assert empty_catalog.json()["data"]["total"] == 0

    empty_filters = await auth_app.client.get(
        "/api/v1/resources/filters", headers=API_HEADERS
    )
    assert empty_filters.status_code == 200
    assert empty_filters.json()["data"]["total_resources"] == 0


async def test_resources_catalog_filtering_sorting_trending_and_filters(auth_app):
    await _seed_catalog_fixtures(auth_app)

    # 1. Only 3 public published resources from approved stores appear
    catalog = await auth_app.client.get("/api/v1/resources", headers=API_HEADERS)
    assert catalog.status_code == 200, catalog.text
    data = catalog.json()["data"]
    assert data["total"] == 3
    # Default sort is popular -> sales_count desc (280, 234, 120)
    assert [item["slug"] for item in data["items"]] == [
        "a-level-physics-formula-sheet",
        "nsu-cse110-complete-notes",
        "bracu-cse220-question-bank",
    ]

    # 2. Search across title / course_code / store name
    by_search = await auth_app.client.get(
        "/api/v1/resources?search=CSE110", headers=API_HEADERS
    )
    assert by_search.status_code == 200
    assert [i["slug"] for i in by_search.json()["data"]["items"]] == [
        "nsu-cse110-complete-notes"
    ]

    # 2b. Filter by store slug
    by_store = await auth_app.client.get(
        "/api/v1/resources?store=sarah_cat", headers=API_HEADERS
    )
    assert by_store.status_code == 200
    assert by_store.json()["data"]["total"] == 2

    # 3. Filter by university (single & multi)
    by_uni = await auth_app.client.get(
        "/api/v1/resources?university=NSU,BRACU", headers=API_HEADERS
    )
    assert by_uni.status_code == 200
    assert by_uni.json()["data"]["total"] == 2

    # 4. Filter by level (accepts A-Level / alevel & University fallback)
    by_alevel = await auth_app.client.get(
        "/api/v1/resources?level=A-Level", headers=API_HEADERS
    )
    assert by_alevel.status_code == 200
    assert [i["slug"] for i in by_alevel.json()["data"]["items"]] == [
        "a-level-physics-formula-sheet"
    ]

    by_uni_level = await auth_app.client.get(
        "/api/v1/resources?level=university", headers=API_HEADERS
    )
    assert by_uni_level.status_code == 200
    assert by_uni_level.json()["data"]["total"] == 2

    # 5. Filter by subject, doc_type, max_price, min_rating
    by_subj = await auth_app.client.get(
        "/api/v1/resources?subject=Physics", headers=API_HEADERS
    )
    assert by_subj.json()["data"]["total"] == 1

    by_doc = await auth_app.client.get(
        "/api/v1/resources?doc_type=Question+Banks", headers=API_HEADERS
    )
    assert [i["slug"] for i in by_doc.json()["data"]["items"]] == [
        "bracu-cse220-question-bank"
    ]

    by_price_rating = await auth_app.client.get(
        "/api/v1/resources?max_price=100&min_rating=4.85", headers=API_HEADERS
    )
    assert [i["slug"] for i in by_price_rating.json()["data"]["items"]] == [
        "nsu-cse110-complete-notes"
    ]

    invalid_doc = await auth_app.client.get(
        "/api/v1/resources?doc_type=Bogus", headers=API_HEADERS
    )
    assert invalid_doc.status_code == 422

    # 6. Price sorting + pagination
    price_asc = await auth_app.client.get(
        "/api/v1/resources?sort=price-asc&page=1&limit=2", headers=API_HEADERS
    )
    assert price_asc.status_code == 200
    p_data = price_asc.json()["data"]
    assert p_data["total_pages"] == 2
    assert [i["price"] for i in p_data["items"]] == [79, 99]

    # 7. Trending & Filters endpoints
    trending = await auth_app.client.get(
        "/api/v1/resources/trending?featured_only=true&limit=2", headers=API_HEADERS
    )
    assert trending.status_code == 200
    t_items = trending.json()["data"]["items"]
    assert len(t_items) == 2
    assert t_items[0]["is_trending"] is True

    filters_res = await auth_app.client.get(
        "/api/v1/resources/filters", headers=API_HEADERS
    )
    assert filters_res.status_code == 200
    f_data = filters_res.json()["data"]
    assert f_data["total_resources"] == 3
    assert f_data["price_range"] == {"min": 79, "max": 180}
    assert any(u["short_name"] == "NSU" and u["count"] == 1 for u in f_data["universities"])
    assert any(lvl["value"] == "university" and lvl["count"] == 2 for lvl in f_data["levels"])
    assert any(s["value"] == "CSE" and s["count"] == 2 for s in f_data["subjects"])


async def test_resource_detail_preview_and_verified_buyer_reviews(auth_app):
    actors = await _seed_catalog_fixtures(auth_app)

    # 1. Detail view as verified buyer shows is_purchased=True, whats_included, related, seller
    detail_buyer = await auth_app.client.get(
        "/api/v1/resources/nsu-cse110-complete-notes",
        headers=actors["buyer_headers"],
    )
    assert detail_buyer.status_code == 200, detail_buyer.text
    d = detail_buyer.json()["data"]
    assert d["slug"] == "nsu-cse110-complete-notes"
    assert d["whats_included"] == [
        "Lecture notes covering Chapters 1 to 10",
        "50+ solved practice questions",
    ]
    assert d["is_purchased"] is True
    assert d["has_reviewed"] is False
    assert d["seller"]["store_slug"] == "sarah_cat"
    assert any(r["slug"] == "bracu-cse220-question-bank" for r in d["related_resources"])

    # Draft & missing resources return 404
    assert (
        await auth_app.client.get(
            "/api/v1/resources/nsu-bba-hidden-draft", headers=API_HEADERS
        )
    ).status_code == 404
    assert (
        await auth_app.client.get("/api/v1/resources/nonexistent-slug", headers=API_HEADERS)
    ).status_code == 404

    # 2. Watermarked preview endpoint
    preview_res = await auth_app.client.get(
        "/api/v1/resources/nsu-cse110-complete-notes/preview", headers=API_HEADERS
    )
    assert preview_res.status_code == 200, preview_res.text
    p = preview_res.json()["data"]
    assert p["preview_count"] == 2
    assert p["total_pages"] == 87
    assert "@sarah_cat" in p["watermark_text"]
    assert p["pages"] == [
        {
            "page_number": 1,
            "image_url": "https://cdn.example.com/previews/cse110-p1.png",
            "is_watermarked": True,
        },
        {
            "page_number": 2,
            "image_url": "https://cdn.example.com/previews/cse110-p2.png",
            "is_watermarked": True,
        },
    ]

    # Preview fallback to thumbnail when preview_pages is null
    fallback_preview = await auth_app.client.get(
        "/api/v1/resources/bracu-cse220-question-bank/preview", headers=API_HEADERS
    )
    assert fallback_preview.status_code == 200
    assert fallback_preview.json()["data"]["preview_count"] == 1

    # 3. Review gating: unauthenticated -> 401
    guest_rev = await auth_app.client.post(
        "/api/v1/resources/nsu-cse110-complete-notes/reviews",
        json={"rating": 5, "comment": "Great notes for finals!"},
        headers=API_HEADERS,
    )
    assert guest_rev.status_code == 401

    # Self-review by seller -> 400
    seller_rev = await auth_app.client.post(
        "/api/v1/resources/nsu-cse110-complete-notes/reviews",
        json={"rating": 5, "comment": "Reviewing my own notes."},
        headers=actors["seller1_headers"],
    )
    assert seller_rev.status_code == 400

    # Non-buyer student -> 403
    non_buyer_rev = await auth_app.client.post(
        "/api/v1/resources/nsu-cse110-complete-notes/reviews",
        json={"rating": 5, "comment": "I did not buy this yet."},
        headers=actors["other_headers"],
    )
    assert non_buyer_rev.status_code == 403

    # Pending (uncompleted) purchase -> 403
    pending_buyer_rev = await auth_app.client.post(
        "/api/v1/resources/bracu-cse220-question-bank/reviews",
        json={"rating": 4, "comment": "Still pending payment."},
        headers=actors["buyer_headers"],
    )
    assert pending_buyer_rev.status_code == 403

    # Verified buyer -> 201 Created, updates resource rating_avg & reviews_count + appears in store reviews
    valid_rev = await auth_app.client.post(
        "/api/v1/resources/nsu-cse110-complete-notes/reviews",
        json={"rating": 5, "comment": "Clean dry-run examples saved my midterm!"},
        headers=actors["buyer_headers"],
    )
    assert valid_rev.status_code == 201, valid_rev.text
    rev_payload = valid_rev.json()["data"]
    assert rev_payload["rating_avg"] == 5.0
    assert rev_payload["reviews_count"] == 1
    assert rev_payload["review"]["reviewer_name"] == "Tanvir Hasan"
    assert rev_payload["review"]["is_verified_purchase"] is True

    # Duplicate review by same buyer -> 409
    dup_rev = await auth_app.client.post(
        "/api/v1/resources/nsu-cse110-complete-notes/reviews",
        json={"rating": 4, "comment": "Trying to review twice."},
        headers=actors["buyer_headers"],
    )
    assert dup_rev.status_code == 409

    # Detail & store reviews reflect the new verified review
    refreshed_detail = await auth_app.client.get(
        "/api/v1/resources/nsu-cse110-complete-notes",
        headers=actors["buyer_headers"],
    )
    rd = refreshed_detail.json()["data"]
    assert rd["has_reviewed"] is True
    assert rd["review_count"] == 1
    assert len(rd["reviews"]) == 1

    store_reviews = await auth_app.client.get(
        "/api/v1/stores/sarah_cat/reviews", headers=API_HEADERS
    )
    assert store_reviews.status_code == 200
    assert store_reviews.json()["data"]["total"] == 1

    # Suspended seller's resources disappear from public endpoints
    async with auth_app.factory() as db:
        seller = await db.get(User, actors["seller1_id"])
        assert seller is not None
        seller.status = UserStatus.SUSPENDED
        await db.commit()

    assert (
        await auth_app.client.get(
            "/api/v1/resources/nsu-cse110-complete-notes", headers=API_HEADERS
        )
    ).status_code == 404
