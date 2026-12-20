import pytest
from sqlalchemy import select

from app.models import Institution, ResourceDocType, ResourcePurchase, ResourceStatus, StoreResource, Suggestion
from tests.test_auth import API_HEADERS, admin_login, register_and_verify
from tests.test_stores_api import _create_approved_store


@pytest.mark.asyncio
async def test_admin_dashboard_sales_and_avg_rating_cards_and_transaction_summary(auth_app):
    seller_id, _ = await _create_approved_store(
        auth_app,
        email="tx_seller@nsu.edu.bd",
        full_name="Tx Seller",
        store_name="Tx Study Hub",
        store_slug="tx_hub",
        approve=True,
    )
    buyer = await register_and_verify(
        auth_app,
        email="tx_buyer@bracu.ac.bd",
        name="Tx Buyer",
        username="tx_buyer",
    )

    async with auth_app.factory() as db:
        nsu = await db.scalar(select(Institution).where(Institution.slug == "nsu"))
        note = StoreResource(
            seller_id=seller_id,
            institution_id=nsu.id,
            slug="tx-summary-notes",
            title="Database Systems Midterm Pack",
            course_code="CSE311",
            doc_type=ResourceDocType.NOTES.value,
            price=250,
            status=ResourceStatus.PUBLISHED.value,
            is_active=True,
        )
        db.add(note)
        await db.flush()
        db.add(
            ResourcePurchase(
                buyer_user_id=buyer["user"]["id"],
                resource_id=note.id,
                amount_paid=250,
                payment_method="bKash",
                transaction_ref="TXN-ADMIN-SUM-1",
                status="completed",
            )
        )
        db.add_all(
            [
                Suggestion(rating=5, description="Great notes platform!"),
                Suggestion(rating=4, description="Very helpful search."),
            ]
        )
        await db.commit()

    await admin_login(auth_app)

    # 1. Dashboard shows Total Sales & Avg Suggestion Rating cards
    dash_res = await auth_app.client.get("/admin/")
    assert dash_res.status_code == 200
    assert "Total Sales" in dash_res.text
    assert "BDT 250" in dash_res.text
    assert "Avg Suggestion Rating" in dash_res.text
    assert "4.5 / 5" in dash_res.text

    # 2. Transaction Summary shows full breakdown and ledger
    tx_res = await auth_app.client.get("/admin/transactions")
    assert tx_res.status_code == 200
    assert "Transaction Summary" in tx_res.text
    assert "BDT 250" in tx_res.text
    assert "Database Systems Midterm Pack" in tx_res.text
    assert "TXN-ADMIN-SUM-1" in tx_res.text
    assert "bKash" in tx_res.text

    # 3. Search filter works on /admin/transactions
    search_res = await auth_app.client.get("/admin/transactions?q=TXN-ADMIN-SUM-1")
    assert search_res.status_code == 200
    assert "Database Systems Midterm Pack" in search_res.text

    # 4. Separate Store Reviews and Note Reviews admin pages render cleanly
    store_rev_page = await auth_app.client.get("/admin/reviews/stores")
    assert store_rev_page.status_code == 200
    assert "Store Reviews" in store_rev_page.text

    note_rev_page = await auth_app.client.get("/admin/reviews/notes")
    assert note_rev_page.status_code == 200
    assert "Note Reviews" in note_rev_page.text
