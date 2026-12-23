from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime

import httpx
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import response_cache
from app.core.config import settings
from app.models import PaymentTransaction, ResourcePurchase, ResourceStatus, StoreResource, User
from app.services.profile_completion import require_complete_profile
from app.schemas.payments import (
    EpsPaymentInitRead,
    EpsPaymentVerifyRead,
    PaymentHistoryItemRead,
    PaymentHistoryListData,
)
from app.services.email import EmailSender, dispatch_email, send_payment_invoice_email


def compute_eps_hash(value: str, hash_key: str) -> str:
    """Compute Base64(HMAC-SHA512(utf8(hash_key), utf8(value))) per EPS v0.4 spec."""
    digest = hmac.new(
        hash_key.encode("utf-8"),
        value.encode("utf-8"),
        hashlib.sha512,
    ).digest()
    return base64.b64encode(digest).decode("utf-8")


def _require_eps_credentials() -> tuple[str, str, str, str, str, str]:
    base_url = settings.EPS_BASE_URL.strip().rstrip("/")
    merchant_id = settings.EPS_MERCHANT_ID.strip()
    store_id = settings.EPS_STORE_ID.strip()
    username = settings.EPS_USERNAME.strip()
    password = settings.EPS_PASSWORD.get_secret_value().strip()
    hash_key = settings.EPS_HASH_KEY.get_secret_value().strip()
    if not all([base_url, merchant_id, store_id, username, password, hash_key]):
        raise HTTPException(
            503,
            "EPS payment gateway credentials are not configured on the server yet.",
        )
    return base_url, merchant_id, store_id, username, password, hash_key


async def _fetch_eps_token(
    client: httpx.AsyncClient,
    *,
    base_url: str,
    username: str,
    password: str,
    hash_key: str,
) -> str:
    x_hash = compute_eps_hash(username, hash_key)
    resp = await client.post(
        f"{base_url}/v1/Auth/GetToken",
        json={"userName": username, "password": password},
        headers={"x-hash": x_hash, "Content-Type": "application/json"},
    )
    if resp.status_code != 200:
        raise HTTPException(502, f"EPS GetToken failed with HTTP {resp.status_code}")
    data = resp.json()
    token = data.get("token")
    if not token:
        err = data.get("errorMessage") or "EPS authentication failed"
        raise HTTPException(502, str(err))
    return str(token)


async def _complete_purchase_unlock(
    db: AsyncSession,
    *,
    buyer: User,
    resource: StoreResource,
    amount_paid: int,
    payment_method: str,
    transaction_ref: str,
) -> ResourcePurchase:
    existing_purchase = await db.scalar(
        select(ResourcePurchase).where(
            ResourcePurchase.buyer_user_id == buyer.id,
            ResourcePurchase.resource_id == resource.id,
        )
    )
    if existing_purchase is not None:
        if existing_purchase.status != "completed":
            existing_purchase.status = "completed"
            existing_purchase.amount_paid = amount_paid
            existing_purchase.payment_method = payment_method
            existing_purchase.transaction_ref = transaction_ref
        return existing_purchase

    purchase = ResourcePurchase(
        buyer_user_id=buyer.id,
        resource_id=resource.id,
        amount_paid=amount_paid,
        payment_method=payment_method,
        transaction_ref=transaction_ref,
        status="completed",
    )
    db.add(purchase)
    resource.sales_count = int(resource.sales_count or 0) + 1

    seller = await db.get(User, resource.seller_id)
    if seller is not None and seller.profile is not None and amount_paid > 0:
        seller.profile.wallet_balance = int(seller.profile.wallet_balance or 0) + int(amount_paid)

    return purchase


async def initialize_eps_payment(
    db: AsyncSession,
    buyer: User,
    resource_slug: str,
    *,
    client_ip: str = "127.0.0.1",
) -> EpsPaymentInitRead:
    require_complete_profile(buyer, "purchase study resources")
    resource = await db.scalar(
        select(StoreResource).where(
            StoreResource.slug == resource_slug,
            StoreResource.deleted_at.is_(None),
            StoreResource.is_active.is_(True),
            StoreResource.status == ResourceStatus.PUBLISHED.value,
        )
    )
    if resource is None:
        raise HTTPException(404, "Published resource not found")

    if resource.seller_id == buyer.id:
        raise HTTPException(400, "You cannot purchase your own uploaded note.")

    existing_purchase = await db.scalar(
        select(ResourcePurchase).where(
            ResourcePurchase.buyer_user_id == buyer.id,
            ResourcePurchase.resource_id == resource.id,
            ResourcePurchase.status == "completed",
        )
    )
    if existing_purchase is not None:
        raise HTTPException(409, "You have already purchased this note. Check My Purchases.")

    now = datetime.now(UTC)
    merchant_tx_id = f"{now:%Y%m%d%H%M%S}{secrets.randbelow(900000) + 100000}"
    customer_order_id = f"NL-{buyer.id}-{resource.id}-{secrets.token_hex(4).upper()}"

    # Free resource unlocks immediately without calling EPS.
    if int(resource.price or 0) <= 0:
        payment = PaymentTransaction(
            buyer_user_id=buyer.id,
            resource_id=resource.id,
            merchant_transaction_id=merchant_tx_id,
            customer_order_id=customer_order_id,
            gateway="FREE",
            amount=0,
            currency="BDT",
            status="success",
            financial_entity="Free Unlock",
            transaction_type="Purchase",
            verified_at=now,
        )
        db.add(payment)
        await _complete_purchase_unlock(
            db,
            buyer=buyer,
            resource=resource,
            amount_paid=0,
            payment_method="Free",
            transaction_ref=merchant_tx_id,
        )
        await db.commit()
        response_cache.invalidate_prefix("resources:", "stores:popular")
        return EpsPaymentInitRead(
            payment_id=payment.id,
            merchant_transaction_id=merchant_tx_id,
            customer_order_id=customer_order_id,
            redirect_url=None,
            amount=0,
            status="success",
            is_free_unlock=True,
            resource_slug=resource.slug,
            resource_title=resource.title,
        )

    base_url, merchant_id, store_id, username, password, hash_key = _require_eps_credentials()
    frontend_origin = (
        settings.FRONTEND_URL.strip()
        or (settings.CORS_ORIGINS[0] if settings.CORS_ORIGINS else "http://localhost:3000")
    ).rstrip("/")

    success_url = (
        f"{frontend_origin}/payment/callback?status=success"
        f"&merchantTransactionId={merchant_tx_id}&slug={resource.slug}"
    )
    fail_url = (
        f"{frontend_origin}/payment/callback?status=fail"
        f"&merchantTransactionId={merchant_tx_id}&slug={resource.slug}"
    )
    cancel_url = (
        f"{frontend_origin}/payment/callback?status=cancel"
        f"&merchantTransactionId={merchant_tx_id}&slug={resource.slug}"
    )

    payment = PaymentTransaction(
        buyer_user_id=buyer.id,
        resource_id=resource.id,
        merchant_transaction_id=merchant_tx_id,
        customer_order_id=customer_order_id,
        gateway="EPS",
        amount=int(resource.price),
        currency="BDT",
        status="pending",
    )
    db.add(payment)
    await db.flush()

    customer_city = (buyer.profile.city if buyer.profile and buyer.profile.city else None) or "Dhaka"
    customer_address = (
        (buyer.profile.address if buyer.profile and buyer.profile.address else None)
        or "Dhaka, Bangladesh"
    )
    customer_phone = (buyer.phone_no or "01700000000").strip()

    init_payload = {
        "merchantId": merchant_id,
        "storeId": store_id,
        "CustomerOrderId": customer_order_id,
        "merchantTransactionId": merchant_tx_id,
        "transactionTypeId": 1,  # 1 = Web
        "totalAmount": int(resource.price),
        "ipAddress": client_ip,
        "version": "1",
        "successUrl": success_url,
        "failUrl": fail_url,
        "cancelUrl": cancel_url,
        "customerName": buyer.full_name,
        "customerEmail": buyer.email,
        "CustomerAddress": customer_address,
        "CustomerAddress2": customer_address,
        "CustomerCity": customer_city,
        "CustomerState": customer_city,
        "CustomerPostcode": "1200",
        "CustomerCountry": "BD",
        "CustomerPhone": customer_phone,
        "ShippingMethod": "NO",
        "NoOfItem": "1",
        "ProductName": resource.title[:120],
        "ProductProfile": "general",
        "ProductCategory": resource.doc_type or "Study Notes",
    }

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            token = await _fetch_eps_token(
                client,
                base_url=base_url,
                username=username,
                password=password,
                hash_key=hash_key,
            )
            init_hash = compute_eps_hash(merchant_tx_id, hash_key)
            resp = await client.post(
                f"{base_url}/v1/EPSEngine/InitializeEPS",
                json=init_payload,
                headers={
                    "x-hash": init_hash,
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
            )
    except httpx.HTTPError as exc:
        payment.status = "failed"
        payment.error_message = f"EPS connection error: {exc}"
        await db.commit()
        raise HTTPException(502, "Unable to connect to EPS payment gateway.") from None

    if resp.status_code != 200:
        payment.status = "failed"
        payment.error_code = str(resp.status_code)
        payment.error_message = f"EPS InitializeEPS returned HTTP {resp.status_code}"
        payment.raw_init_response = resp.text[:2000]
        await db.commit()
        raise HTTPException(502, payment.error_message)

    data = resp.json()
    payment.raw_init_response = json.dumps(data)[:4000]
    redirect_url = data.get("RedirectURL") or data.get("redirectURL")
    eps_tx_id = data.get("TransactionId") or data.get("transactionId")
    err_msg = data.get("ErrorMessage") or data.get("errorMessage")
    err_code = data.get("ErrorCode") or data.get("errorCode")

    if not redirect_url:
        payment.status = "failed"
        payment.error_code = str(err_code) if err_code else None
        payment.error_message = str(err_msg or "EPS did not return a RedirectURL")
        await db.commit()
        raise HTTPException(502, payment.error_message)

    payment.eps_transaction_id = str(eps_tx_id) if eps_tx_id else None
    payment.redirect_url = str(redirect_url)
    await db.commit()

    return EpsPaymentInitRead(
        payment_id=payment.id,
        merchant_transaction_id=payment.merchant_transaction_id,
        customer_order_id=payment.customer_order_id,
        eps_transaction_id=payment.eps_transaction_id,
        redirect_url=payment.redirect_url,
        amount=payment.amount,
        currency=payment.currency,
        status=payment.status,
        is_free_unlock=False,
        resource_slug=resource.slug,
        resource_title=resource.title,
    )


async def verify_eps_payment(
    db: AsyncSession,
    buyer: User,
    merchant_transaction_id: str,
    *,
    callback_status: str | None = None,
    email_sender: EmailSender | None = None,
    background_tasks: BackgroundTasks | None = None,
) -> EpsPaymentVerifyRead:
    payment = await db.scalar(
        select(PaymentTransaction).where(
            PaymentTransaction.merchant_transaction_id == merchant_transaction_id.strip(),
            PaymentTransaction.buyer_user_id == buyer.id,
        )
    )
    if payment is None:
        raise HTTPException(404, "Payment transaction not found")

    resource = await db.get(StoreResource, payment.resource_id)
    if resource is None:
        raise HTTPException(404, "Associated resource not found")

    # Idempotent return if already verified
    if payment.status == "success":
        return EpsPaymentVerifyRead(
            payment_id=payment.id,
            merchant_transaction_id=payment.merchant_transaction_id,
            customer_order_id=payment.customer_order_id,
            eps_transaction_id=payment.eps_transaction_id,
            status=payment.status,
            amount=payment.amount,
            currency=payment.currency,
            financial_entity=payment.financial_entity,
            transaction_type=payment.transaction_type,
            eps_transaction_date=payment.eps_transaction_date,
            error_message=payment.error_message,
            resource_slug=resource.slug,
            resource_title=resource.title,
            unlocked=True,
            verified_at=payment.verified_at,
        )

    base_url, _merchant_id, _store_id, username, password, hash_key = _require_eps_credentials()

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            token = await _fetch_eps_token(
                client,
                base_url=base_url,
                username=username,
                password=password,
                hash_key=hash_key,
            )
            verify_hash = compute_eps_hash(payment.merchant_transaction_id, hash_key)
            resp = await client.get(
                f"{base_url}/v1/EPSEngine/CheckMerchantTransactionStatus",
                params={"merchantTransactionId": payment.merchant_transaction_id},
                headers={
                    "x-hash": verify_hash,
                    "Authorization": f"Bearer {token}",
                },
            )
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Unable to verify payment with EPS: {exc}") from None

    if resp.status_code != 200:
        raise HTTPException(502, f"EPS verification returned HTTP {resp.status_code}")

    data = resp.json()
    payment.raw_verify_response = json.dumps(data)[:4000]
    eps_status = str(data.get("Status") or data.get("status") or "").strip()
    financial_entity = data.get("FinancialEntity") or data.get("financialEntity")
    tx_type = data.get("TransactionType") or data.get("transactionType")
    tx_date = data.get("TransactionDate") or data.get("transactionDate")
    err_code = data.get("ErrorCode") or data.get("errorCode")
    err_msg = data.get("ErrorMessage") or data.get("errorMessage")

    payment.financial_entity = str(financial_entity) if financial_entity else None
    payment.transaction_type = str(tx_type) if tx_type else None
    payment.eps_transaction_date = str(tx_date) if tx_date else None
    payment.error_code = str(err_code) if err_code else None
    payment.error_message = str(err_msg) if err_msg else None

    try:
        verified_amount = float(data.get("TotalAmount") or data.get("totalAmount") or 0)
    except (TypeError, ValueError):
        verified_amount = 0.0

    is_success = eps_status.lower() == "success" and verified_amount >= float(payment.amount)
    if is_success:
        payment.status = "success"
        payment.verified_at = datetime.now(UTC)
        await _complete_purchase_unlock(
            db,
            buyer=buyer,
            resource=resource,
            amount_paid=payment.amount,
            payment_method=payment.financial_entity or "EPS",
            transaction_ref=payment.merchant_transaction_id,
        )
        await db.commit()
        response_cache.invalidate_prefix("resources:", "stores:popular")
        if email_sender is not None:
            paid_at_str = payment.verified_at.strftime("%Y-%m-%d %H:%M UTC")
            await dispatch_email(
                background_tasks,
                send_payment_invoice_email,
                email_sender,
                to_email=buyer.email,
                full_name=buyer.full_name,
                invoice_number=payment.merchant_transaction_id,
                eps_transaction_id=payment.eps_transaction_id,
                resource_title=resource.title,
                course_code=resource.course_code,
                amount_bdt=payment.amount,
                payment_method=payment.financial_entity or "EPS",
                paid_at_str=paid_at_str,
            )
        unlocked = True
    else:
        if callback_status == "cancel" or eps_status.lower() in {"cancel", "cancelled"}:
            payment.status = "cancelled"
        else:
            payment.status = "failed"
        if not payment.error_message:
            payment.error_message = f"Payment status: {eps_status or callback_status or 'failed'}"
        await db.commit()
        unlocked = False

    return EpsPaymentVerifyRead(
        payment_id=payment.id,
        merchant_transaction_id=payment.merchant_transaction_id,
        customer_order_id=payment.customer_order_id,
        eps_transaction_id=payment.eps_transaction_id,
        status=payment.status,
        amount=payment.amount,
        currency=payment.currency,
        financial_entity=payment.financial_entity,
        transaction_type=payment.transaction_type,
        eps_transaction_date=payment.eps_transaction_date,
        error_message=payment.error_message,
        resource_slug=resource.slug,
        resource_title=resource.title,
        unlocked=unlocked,
        verified_at=payment.verified_at,
    )


async def list_my_payment_history(db: AsyncSession, user: User) -> PaymentHistoryListData:
    rows = list(
        (
            await db.scalars(
                select(PaymentTransaction)
                .where(PaymentTransaction.buyer_user_id == user.id)
                .order_by(PaymentTransaction.created_at.desc(), PaymentTransaction.id.desc())
            )
        ).all()
    )
    items = [
        PaymentHistoryItemRead(
            id=row.id,
            merchant_transaction_id=row.merchant_transaction_id,
            customer_order_id=row.customer_order_id,
            eps_transaction_id=row.eps_transaction_id,
            gateway=row.gateway,
            amount=row.amount,
            currency=row.currency,
            status=row.status,
            financial_entity=row.financial_entity,
            transaction_type=row.transaction_type,
            eps_transaction_date=row.eps_transaction_date,
            error_message=row.error_message,
            resource_id=row.resource_id,
            resource_slug=row.resource.slug if row.resource else "",
            resource_title=row.resource.title if row.resource else f"Resource #{row.resource_id}",
            verified_at=row.verified_at,
            created_at=row.created_at,
        )
        for row in rows
    ]
    return PaymentHistoryListData(total=len(items), items=items)
