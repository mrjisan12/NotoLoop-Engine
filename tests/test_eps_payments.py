import json
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models import Institution, PaymentTransaction, ResourceDocType, ResourcePurchase, ResourceStatus, StoreResource, User
from app.services.eps_payment import compute_eps_hash
from tests.test_auth import API_HEADERS, register_and_verify
from tests.test_stores_api import _create_approved_store


def test_compute_eps_hash_produces_deterministic_base64_hmac_sha512():
    sig = compute_eps_hash("dt_merchant@eps.com.bd", "SFNLQHJlY2lwZXdhbGEjYTc3Zi1mOTQ5NWZhY2M2ZTZuZXQ=")
    assert isinstance(sig, str)
    assert len(sig) == 88  # 64-byte SHA512 digest base64-encoded is always 88 chars
    assert sig == compute_eps_hash(
        "dt_merchant@eps.com.bd", "SFNLQHJlY2lwZXdhbGEjYTc3Zi1mOTQ5NWZhY2M2ZTZuZXQ="
    )


@pytest.mark.asyncio
async def test_eps_payment_init_verify_unlock_and_history_flow(auth_app, monkeypatch):
    monkeypatch.setattr(settings, "EPS_BASE_URL", "https://sandboxpgapi.eps.com.bd")
    monkeypatch.setattr(settings, "EPS_MERCHANT_ID", "094980ee-test-merchant")
    monkeypatch.setattr(settings, "EPS_STORE_ID", "35b518f6-test-store")
    monkeypatch.setattr(settings, "EPS_USERNAME", "merchant@notoloop.com")
    monkeypatch.setattr(settings, "EPS_PASSWORD", SimpleNamespace(get_secret_value=lambda: "secret"))
    monkeypatch.setattr(
        settings,
        "EPS_HASH_KEY",
        SimpleNamespace(get_secret_value=lambda: "SFNLQHJlY2lwZXdhbGEjYTc3Zi1mOTQ5NWZhY2M2ZTZuZXQ="),
    )

    seller_id, _ = await _create_approved_store(
        auth_app,
        email="eps_seller@nsu.edu.bd",
        full_name="EPS Seller",
        store_name="EPS Study Hub",
        store_slug="eps_hub",
        approve=True,
    )
    buyer_auth = await register_and_verify(
        auth_app,
        email="eps_buyer@bracu.ac.bd",
        name="EPS Buyer",
        username="eps_buyer",
    )
    buyer_headers = {**API_HEADERS, "Authorization": f"Bearer {buyer_auth['access_token']}"}

    async with auth_app.factory() as db:
        from app.models import User

        buyer_user = await db.get(User, buyer_auth["user"]["id"])
        buyer_user.is_profile_approved = True
        nsu = await db.scalar(select(Institution).where(Institution.slug == "nsu"))
        note = StoreResource(
            seller_id=seller_id,
            institution_id=nsu.id,
            slug="eps-test-cse110-notes",
            title="EPS Test CSE110 Notes",
            course_code="CSE110",
            doc_type=ResourceDocType.NOTES.value,
            price=150,
            status=ResourceStatus.PUBLISHED.value,
            is_active=True,
        )
        db.add(note)
        await db.commit()
        note_id = note.id

    captured_calls = []

    class FakeResponse:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            captured_calls.append(("POST", url, json, headers))
            if url.endswith("/v1/Auth/GetToken"):
                return FakeResponse(200, {"token": "eps-jwt-token", "errorCode": None})
            if url.endswith("/v1/EPSEngine/InitializeEPS"):
                return FakeResponse(
                    200,
                    {
                        "TransactionId": "eps-tx-uuid-1234",
                        "RedirectURL": "https://pg.eps.com.bd/PG?data=eps-tx-uuid-1234",
                        "ErrorMessage": "",
                        "ErrorCode": None,
                    },
                )
            return FakeResponse(404, {})

        async def get(self, url, params=None, headers=None):
            captured_calls.append(("GET", url, params, headers))
            if url.endswith("/v1/EPSEngine/CheckMerchantTransactionStatus"):
                return FakeResponse(
                    200,
                    {
                        "MerchantTransactionId": params["merchantTransactionId"],
                        "Status": "Success",
                        "TotalAmount": "150.00",
                        "TransactionDate": "18 Dec 2026 10:00:00 PM",
                        "TransactionType": "Purchase",
                        "FinancialEntity": "bKash",
                        "ErrorCode": "",
                        "ErrorMessage": "",
                    },
                )
            return FakeResponse(404, {})

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    # 1. Initialize EPS payment
    init_res = await auth_app.client.post(
        "/api/v1/payments/eps/init",
        json={"resource_slug": "eps-test-cse110-notes"},
        headers=buyer_headers,
    )
    assert init_res.status_code == 200, init_res.text
    init_data = init_res.json()["data"]
    assert init_data["redirect_url"] == "https://pg.eps.com.bd/PG?data=eps-tx-uuid-1234"
    assert init_data["amount"] == 150
    assert init_data["status"] == "pending"
    merchant_tx_id = init_data["merchant_transaction_id"]
    assert len(merchant_tx_id) >= 10

    # 2. Verify EPS payment -> unlocks note & credits seller wallet
    verify_res = await auth_app.client.get(
        f"/api/v1/payments/eps/verify?merchant_transaction_id={merchant_tx_id}&callback_status=success",
        headers=buyer_headers,
    )
    assert verify_res.status_code == 200, verify_res.text
    verify_data = verify_res.json()["data"]
    assert verify_data["unlocked"] is True
    assert verify_data["status"] == "success"
    assert verify_data["financial_entity"] == "bKash"

    # 3. Idempotent re-verify does not double-credit seller
    verify_again = await auth_app.client.get(
        f"/api/v1/payments/eps/verify?merchant_transaction_id={merchant_tx_id}",
        headers=buyer_headers,
    )
    assert verify_again.status_code == 200
    assert verify_again.json()["data"]["unlocked"] is True

    # 4. Payment history lists transaction
    hist_res = await auth_app.client.get("/api/v1/payments/history", headers=buyer_headers)
    assert hist_res.status_code == 200
    assert hist_res.json()["data"]["total"] == 1
    assert hist_res.json()["data"]["items"][0]["merchant_transaction_id"] == merchant_tx_id

    # 5. DB state check: PaymentTransaction, ResourcePurchase, sales_count, seller wallet_balance
    async with auth_app.factory() as db:
        pt = await db.scalar(
            select(PaymentTransaction).where(
                PaymentTransaction.merchant_transaction_id == merchant_tx_id
            )
        )
        assert pt is not None and pt.status == "success" and pt.eps_transaction_id == "eps-tx-uuid-1234"

        purchase = await db.scalar(
            select(ResourcePurchase).where(ResourcePurchase.resource_id == note_id)
        )
        assert purchase is not None and purchase.status == "completed" and purchase.amount_paid == 150

        updated_note = await db.get(StoreResource, note_id)
        assert updated_note.sales_count == 1

        seller = await db.get(User, seller_id)
        assert seller.profile.wallet_balance == 150

    # 6. Student library & transactions reflect the verified purchase without duplication
    lib_res = await auth_app.client.get("/api/v1/users/me/library", headers=buyer_headers)
    assert lib_res.status_code == 200
    assert lib_res.json()["data"]["total"] == 1
    assert lib_res.json()["data"]["items"][0]["slug"] == "eps-test-cse110-notes"

    tx_res = await auth_app.client.get("/api/v1/users/me/transactions", headers=buyer_headers)
    assert tx_res.status_code == 200
    tx_items = tx_res.json()["data"]["items"]
    assert len(tx_items) == 1
    assert tx_items[0]["kind"] == "purchase"
    assert tx_items[0]["payment_method"] == "bKash"
    assert tx_items[0]["reference_code"] == merchant_tx_id

    # 7. Payment invoice email was sent once to buyer
    invoice_emails = [
        m for m in auth_app.email_sender.sent
        if m["to_email"] == "eps_buyer@bracu.ac.bd" and "Payment Invoice" in m["subject"]
    ]
    assert len(invoice_emails) == 1
    assert merchant_tx_id in invoice_emails[0]["html_body"]
    assert "BDT 150" in invoice_emails[0]["html_body"]
