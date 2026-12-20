from __future__ import annotations

import secrets

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_resource_download_token
from app.models import (
    PaymentTransaction,
    ResourcePurchase,
    ResourceStatus,
    StoreFollow,
    StoreResource,
    StoreReview,
    User,
    WithdrawalRequest,
    WithdrawalStatus,
)
from app.schemas.dashboard import (
    AnalyticsSummaryRead,
    DashboardOverviewRead,
    NoteAnalyticsItemRead,
    PurchasedLibraryItemRead,
    PurchasedLibraryListData,
    TransactionHistoryData,
    TransactionItemRead,
    WithdrawalCreateInput,
    WithdrawalListData,
    WithdrawalRead,
)
from app.services.profile_completion import compute_profile_completion
from app.services.storage import FileStorage


async def get_student_dashboard_overview(
    db: AsyncSession, user: User
) -> DashboardOverviewRead:
    profile = user.profile
    wallet_balance = profile.wallet_balance if profile else 0
    completion = compute_profile_completion(user)

    notes_agg = (
        await db.execute(
            select(
                func.count(StoreResource.id),
                func.coalesce(func.sum(StoreResource.sales_count), 0),
                func.coalesce(func.sum(StoreResource.sales_count * StoreResource.price), 0),
            ).where(
                StoreResource.seller_id == user.id,
                StoreResource.deleted_at.is_(None),
            )
        )
    ).one()
    total_notes_count = int(notes_agg[0] or 0)
    total_sales_count = int(notes_agg[1] or 0)
    total_earnings = int(notes_agg[2] or 0)

    published_notes_count = int(
        (
            await db.scalar(
                select(func.count(StoreResource.id)).where(
                    StoreResource.seller_id == user.id,
                    StoreResource.deleted_at.is_(None),
                    StoreResource.status == ResourceStatus.PUBLISHED.value,
                    StoreResource.is_active.is_(True),
                )
            )
        )
        or 0
    )

    followers_count = int(
        (
            await db.scalar(
                select(func.count(StoreFollow.id)).where(StoreFollow.store_owner_id == user.id)
            )
        )
        or 0
    )

    reviews_agg = (
        await db.execute(
            select(
                func.count(StoreReview.id),
                func.coalesce(func.avg(StoreReview.rating), 0.0),
            ).where(
                StoreReview.store_owner_id == user.id,
                StoreReview.is_active.is_(True),
            )
        )
    ).one()
    reviews_count = int(reviews_agg[0] or 0)
    average_rating = round(float(reviews_agg[1] or 0.0), 1)

    purchased_notes_count = int(
        (
            await db.scalar(
                select(func.count(ResourcePurchase.id)).where(
                    ResourcePurchase.buyer_user_id == user.id,
                    ResourcePurchase.status == "completed",
                )
            )
        )
        or 0
    )

    pending_withdrawals_amount = int(
        (
            await db.scalar(
                select(func.coalesce(func.sum(WithdrawalRequest.amount), 0)).where(
                    WithdrawalRequest.user_id == user.id,
                    WithdrawalRequest.status != WithdrawalStatus.COMPLETE.value,
                )
            )
        )
        or 0
    )

    return DashboardOverviewRead(
        wallet_balance=wallet_balance,
        total_sales_count=total_sales_count,
        total_earnings=total_earnings,
        published_notes_count=published_notes_count,
        total_notes_count=total_notes_count,
        followers_count=followers_count,
        average_rating=average_rating,
        reviews_count=reviews_count,
        purchased_notes_count=purchased_notes_count,
        pending_withdrawals_amount=pending_withdrawals_amount,
        profile_completion_percentage=completion.percentage,
        is_profile_approved=user.is_profile_approved,
        has_store=bool(profile and profile.has_store),
        is_store_published=bool(profile.is_store_published) if profile else True,
    )


async def list_purchased_library(
    db: AsyncSession, user: User, storage: FileStorage | None = None
) -> PurchasedLibraryListData:
    rows = (
        await db.execute(
            select(ResourcePurchase, StoreResource, User)
            .join(StoreResource, StoreResource.id == ResourcePurchase.resource_id)
            .join(User, User.id == StoreResource.seller_id)
            .where(
                ResourcePurchase.buyer_user_id == user.id,
                ResourcePurchase.status == "completed",
            )
            .order_by(ResourcePurchase.created_at.desc(), ResourcePurchase.id.desc())
        )
    ).all()

    items: list[PurchasedLibraryItemRead] = []
    for purchase, resource, seller in rows:
        token = (
            create_resource_download_token(resource.id, user.id, resource.file_key)
            if resource.file_key
            else None
        )
        thumb_url = storage.url(resource.thumbnail_key) if storage and resource.thumbnail_key else None
        items.append(
            PurchasedLibraryItemRead(
                purchase_id=purchase.id,
                resource_id=resource.id,
                slug=resource.slug,
                title=resource.title,
                course_code=resource.course_code,
                doc_type=resource.doc_type,
                page_count=resource.page_count,
                thumbnail_url=thumb_url,
                seller_name=seller.full_name,
                seller_store_slug=seller.profile.store_slug if seller.profile else seller.username,
                amount_paid=purchase.amount_paid,
                purchased_at=purchase.created_at,
                download_url=f"/downloads/resources/{token}" if token else "",
            )
        )
    return PurchasedLibraryListData(total=len(items), items=items)


async def get_creator_analytics(db: AsyncSession, user: User) -> AnalyticsSummaryRead:
    notes = list(
        (
            await db.scalars(
                select(StoreResource)
                .where(
                    StoreResource.seller_id == user.id,
                    StoreResource.deleted_at.is_(None),
                )
                .order_by(StoreResource.sales_count.desc(), StoreResource.id.desc())
            )
        ).all()
    )
    items: list[NoteAnalyticsItemRead] = []
    total_sales = 0
    total_downloads = 0
    total_earnings = 0
    rated_sum = 0.0
    rated_count = 0
    for note in notes:
        earnings = note.sales_count * note.price
        total_sales += note.sales_count
        total_downloads += note.downloads_count
        total_earnings += earnings
        if note.reviews_count > 0:
            rated_sum += note.rating_avg * note.reviews_count
            rated_count += note.reviews_count
        items.append(
            NoteAnalyticsItemRead(
                resource_id=note.id,
                slug=note.slug,
                title=note.title,
                course_code=note.course_code,
                status=note.status,
                price=note.price,
                sales_count=note.sales_count,
                downloads_count=note.downloads_count,
                earnings=earnings,
                rating_avg=note.rating_avg,
                reviews_count=note.reviews_count,
            )
        )
    avg_rating = round(rated_sum / rated_count, 1) if rated_count > 0 else 0.0
    return AnalyticsSummaryRead(
        total_sales_count=total_sales,
        total_downloads_count=total_downloads,
        total_earnings=total_earnings,
        average_rating=avg_rating,
        notes=items,
    )


async def list_student_transactions(
    db: AsyncSession, user: User
) -> TransactionHistoryData:
    account_balance = user.profile.wallet_balance if user.profile else 0
    tx_items: list[TransactionItemRead] = []
    seen_tx_refs: set[str] = set()

    purchases = (
        await db.execute(
            select(ResourcePurchase, StoreResource, User.full_name)
            .join(StoreResource, StoreResource.id == ResourcePurchase.resource_id)
            .join(User, User.id == StoreResource.seller_id)
            .where(ResourcePurchase.buyer_user_id == user.id)
            .order_by(ResourcePurchase.created_at.desc())
        )
    ).all()
    for purchase, resource, seller_name in purchases:
        if purchase.transaction_ref:
            seen_tx_refs.add(purchase.transaction_ref)
        tx_items.append(
            TransactionItemRead(
                id=f"purchase-{purchase.id}",
                kind="purchase",
                title=f"Purchased: {resource.title}",
                amount=purchase.amount_paid,
                direction="debit",
                status=purchase.status,
                reference_code=purchase.transaction_ref,
                payment_method=purchase.payment_method or "EPS",
                counterparty=seller_name or "Creator",
                resource_slug=resource.slug,
                created_at=purchase.created_at,
            )
        )

    payment_attempts = (
        await db.execute(
            select(PaymentTransaction, StoreResource)
            .join(StoreResource, StoreResource.id == PaymentTransaction.resource_id)
            .where(PaymentTransaction.buyer_user_id == user.id)
            .order_by(PaymentTransaction.created_at.desc())
        )
    ).all()
    for pt, resource in payment_attempts:
        if pt.status == "success" and pt.merchant_transaction_id in seen_tx_refs:
            continue
        tx_items.append(
            TransactionItemRead(
                id=f"eps-{pt.id}",
                kind="payment_attempt" if pt.status != "success" else "purchase",
                title=f"Checkout: {resource.title}",
                amount=pt.amount,
                direction="debit",
                status=pt.status,
                reference_code=pt.merchant_transaction_id,
                payment_method=pt.financial_entity or "EPS Gateway",
                counterparty="EPS Payment Gateway",
                resource_slug=resource.slug,
                created_at=pt.created_at,
            )
        )

    sales = (
        await db.execute(
            select(ResourcePurchase, StoreResource, User.full_name)
            .join(StoreResource, StoreResource.id == ResourcePurchase.resource_id)
            .join(User, User.id == ResourcePurchase.buyer_user_id)
            .where(
                StoreResource.seller_id == user.id,
                ResourcePurchase.status == "completed",
            )
            .order_by(ResourcePurchase.created_at.desc())
        )
    ).all()
    for sale, resource, buyer_name in sales:
        tx_items.append(
            TransactionItemRead(
                id=f"sale-{sale.id}",
                kind="sale",
                title=f"Note Sale: {resource.title}",
                amount=sale.amount_paid,
                direction="credit",
                status="completed",
                reference_code=sale.transaction_ref,
                payment_method=sale.payment_method or "EPS",
                counterparty=buyer_name or "Buyer",
                resource_slug=resource.slug,
                created_at=sale.created_at,
            )
        )

    withdrawals = list(
        (
            await db.scalars(
                select(WithdrawalRequest)
                .where(WithdrawalRequest.user_id == user.id)
                .order_by(WithdrawalRequest.created_at.desc())
            )
        ).all()
    )
    for w in withdrawals:
        tx_items.append(
            TransactionItemRead(
                id=f"withdrawal-{w.id}",
                kind="withdrawal",
                title=f"Withdrawal ({w.payout_method})",
                amount=w.amount,
                direction="debit",
                status=w.status,
                reference_code=w.reference_code,
                payment_method=w.payout_method,
                counterparty=w.payout_account,
                created_at=w.created_at,
            )
        )

    tx_items.sort(key=lambda item: item.created_at, reverse=True)
    return TransactionHistoryData(
        account_balance=account_balance,
        total=len(tx_items),
        items=tx_items,
    )


def _serialize_withdrawal(
    row: WithdrawalRequest, storage: FileStorage | None
) -> WithdrawalRead:
    proof_url = storage.url(row.proof_image_key) if storage and row.proof_image_key else None
    return WithdrawalRead(
        id=row.id,
        reference_code=row.reference_code,
        amount=row.amount,
        payout_method=row.payout_method,
        payout_account=row.payout_account,
        status=row.status,
        proof_image_url=proof_url,
        student_note=row.student_note,
        admin_note=row.admin_note,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def list_withdrawals(
    db: AsyncSession, user: User, storage: FileStorage | None = None
) -> WithdrawalListData:
    account_balance = user.profile.wallet_balance if user.profile else 0
    rows = list(
        (
            await db.scalars(
                select(WithdrawalRequest)
                .where(WithdrawalRequest.user_id == user.id)
                .order_by(WithdrawalRequest.created_at.desc(), WithdrawalRequest.id.desc())
            )
        ).all()
    )
    items = [_serialize_withdrawal(row, storage) for row in rows]
    return WithdrawalListData(
        account_balance=account_balance,
        minimum_withdrawal_amount=100,
        total=len(items),
        items=items,
    )


async def create_withdrawal_request(
    db: AsyncSession,
    user: User,
    payload: WithdrawalCreateInput,
    storage: FileStorage | None = None,
) -> WithdrawalRead:
    if not payload.policy_acknowledged:
        raise HTTPException(
            422,
            "You must read and acknowledge the Withdrawal Policy before submitting a request.",
        )

    profile = user.profile
    if profile is None or not profile.payout_method:
        raise HTTPException(
            400,
            "Configure a receiving payout account (bKash, Nagad, or Bank Account) before requesting a withdrawal.",
        )

    if profile.wallet_balance < payload.amount:
        raise HTTPException(
            400,
            f"Insufficient wallet balance. Available balance is BDT {profile.wallet_balance}.",
        )

    if profile.payout_method in {"bKash", "Nagad"}:
        payout_account = profile.payout_wallet or ""
    else:
        payout_account = f"{profile.bank_name or 'Bank'} • {profile.bank_account_number or ''}".strip(" •")

    if not payout_account:
        raise HTTPException(400, "Payout account details are incomplete.")

    profile.wallet_balance -= payload.amount
    student_note = (payload.student_note or "").strip() or None
    req = WithdrawalRequest(
        user_id=user.id,
        amount=payload.amount,
        payout_method=profile.payout_method,
        payout_account=payout_account,
        status=WithdrawalStatus.APPROVAL_PENDING.value,
        policy_acknowledged=True,
        reference_code=f"WD-{secrets.token_hex(4).upper()}",
        student_note=student_note,
    )
    db.add(req)
    await db.commit()
    await db.refresh(req)
    return _serialize_withdrawal(req, storage)
