from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased

from app.admin.dependencies import AdminDB
from app.admin.services.common import PAGE_SIZE
from app.admin.templating import render
from app.models import (
    PaymentTransaction,
    ResourcePurchase,
    StoreResource,
    User,
    UserProfile,
    WithdrawalRequest,
    WithdrawalStatus,
)
from app.permissions.dependencies import require_permission

router = APIRouter(prefix="/transactions")


@router.get("", name="admin_transactions", dependencies=[Depends(require_permission("transactions:read"))])
async def transaction_summary(
    request: Request,
    db: AdminDB,
    q: str = Query(default="", max_length=100),
    method: str = Query(default="", max_length=40),
    page: int = Query(default=1, ge=1),
):
    # 1. Platform financial totals
    sales_row = (
        await db.execute(
            select(
                func.coalesce(func.sum(ResourcePurchase.amount_paid), 0),
                func.count(ResourcePurchase.id),
            ).where(ResourcePurchase.status == "completed")
        )
    ).one()
    total_sales_bdt = int(sales_row[0] or 0)
    total_sales_count = int(sales_row[1] or 0)

    eps_success_row = (
        await db.execute(
            select(
                func.coalesce(func.sum(PaymentTransaction.amount), 0),
                func.count(PaymentTransaction.id),
            ).where(PaymentTransaction.status == "success")
        )
    ).one()
    eps_verified_bdt = int(eps_success_row[0] or 0)
    eps_verified_count = int(eps_success_row[1] or 0)

    eps_attempt_counts = dict(
        (
            await db.execute(
                select(PaymentTransaction.status, func.count(PaymentTransaction.id)).group_by(
                    PaymentTransaction.status
                )
            )
        ).all()
    )

    total_creator_wallets_bdt = int(
        (await db.scalar(select(func.coalesce(func.sum(UserProfile.wallet_balance), 0)))) or 0
    )

    withdrawals_completed_bdt = int(
        (
            await db.scalar(
                select(func.coalesce(func.sum(WithdrawalRequest.amount), 0)).where(
                    WithdrawalRequest.status == WithdrawalStatus.COMPLETE.value
                )
            )
        )
        or 0
    )
    withdrawals_pending_bdt = int(
        (
            await db.scalar(
                select(func.coalesce(func.sum(WithdrawalRequest.amount), 0)).where(
                    WithdrawalRequest.status.in_(
                        [
                            WithdrawalStatus.APPROVAL_PENDING.value,
                            WithdrawalStatus.REQUEST_APPROVED.value,
                            WithdrawalStatus.TRANSFER_IN_PROGRESS.value,
                        ]
                    )
                )
            )
        )
        or 0
    )

    # 2. Breakdown by payment method
    method_breakdown = (
        await db.execute(
            select(
                ResourcePurchase.payment_method,
                func.count(ResourcePurchase.id),
                func.coalesce(func.sum(ResourcePurchase.amount_paid), 0),
            )
            .where(ResourcePurchase.status == "completed")
            .group_by(ResourcePurchase.payment_method)
            .order_by(func.coalesce(func.sum(ResourcePurchase.amount_paid), 0).desc())
        )
    ).all()

    # 3. Top selling notes & top earning creators
    top_notes = (
        await db.execute(
            select(
                StoreResource.title,
                StoreResource.slug,
                func.count(ResourcePurchase.id).label("sales_cnt"),
                func.coalesce(func.sum(ResourcePurchase.amount_paid), 0).label("revenue"),
            )
            .join(ResourcePurchase, ResourcePurchase.resource_id == StoreResource.id)
            .where(ResourcePurchase.status == "completed")
            .group_by(StoreResource.id, StoreResource.title, StoreResource.slug)
            .order_by(func.coalesce(func.sum(ResourcePurchase.amount_paid), 0).desc())
            .limit(5)
        )
    ).all()

    top_creators = (
        await db.execute(
            select(
                User.full_name,
                User.email,
                func.count(ResourcePurchase.id).label("sales_cnt"),
                func.coalesce(func.sum(ResourcePurchase.amount_paid), 0).label("revenue"),
            )
            .join(StoreResource, StoreResource.seller_id == User.id)
            .join(ResourcePurchase, ResourcePurchase.resource_id == StoreResource.id)
            .where(ResourcePurchase.status == "completed")
            .group_by(User.id, User.full_name, User.email)
            .order_by(func.coalesce(func.sum(ResourcePurchase.amount_paid), 0).desc())
            .limit(5)
        )
    ).all()

    # 4. Paginated & searchable purchase ledger
    Buyer = aliased(User)
    Seller = aliased(User)
    filters = []
    cleaned_method = (method or "").strip()
    if cleaned_method:
        filters.append(ResourcePurchase.payment_method == cleaned_method)
    cleaned_q = (q or "").strip()
    if cleaned_q:
        like_q = f"%{cleaned_q}%"
        search_clauses = [
            ResourcePurchase.transaction_ref.ilike(like_q),
            ResourcePurchase.payment_method.ilike(like_q),
            StoreResource.title.ilike(like_q),
            Buyer.full_name.ilike(like_q),
            Buyer.email.ilike(like_q),
            Seller.full_name.ilike(like_q),
        ]
        numeric_q = cleaned_q.lstrip("#")
        if numeric_q.isdigit():
            search_clauses.append(ResourcePurchase.id == int(numeric_q))
        filters.append(or_(*search_clauses))

    count = int(
        (
            await db.scalar(
                select(func.count(ResourcePurchase.id))
                .select_from(ResourcePurchase)
                .join(StoreResource, StoreResource.id == ResourcePurchase.resource_id)
                .join(Buyer, Buyer.id == ResourcePurchase.buyer_user_id)
                .join(Seller, Seller.id == StoreResource.seller_id)
                .where(*filters)
            )
        )
        or 0
    )
    total_pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, total_pages)

    ledger_rows = (
        await db.execute(
            select(
                ResourcePurchase,
                StoreResource.title.label("note_title"),
                StoreResource.slug.label("note_slug"),
                Buyer.full_name.label("buyer_name"),
                Buyer.email.label("buyer_email"),
                Seller.full_name.label("seller_name"),
            )
            .join(StoreResource, StoreResource.id == ResourcePurchase.resource_id)
            .join(Buyer, Buyer.id == ResourcePurchase.buyer_user_id)
            .join(Seller, Seller.id == StoreResource.seller_id)
            .where(*filters)
            .order_by(ResourcePurchase.created_at.desc(), ResourcePurchase.id.desc())
            .offset((page - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
        )
    ).all()

    return render(
        request,
        "transactions.html",
        title="Transaction Summary",
        active_page="transactions",
        total_sales_bdt=total_sales_bdt,
        total_sales_count=total_sales_count,
        eps_verified_bdt=eps_verified_bdt,
        eps_verified_count=eps_verified_count,
        eps_pending_count=int(eps_attempt_counts.get("pending", 0)),
        eps_failed_count=int(eps_attempt_counts.get("failed", 0))
        + int(eps_attempt_counts.get("cancelled", 0)),
        total_creator_wallets_bdt=total_creator_wallets_bdt,
        withdrawals_completed_bdt=withdrawals_completed_bdt,
        withdrawals_pending_bdt=withdrawals_pending_bdt,
        method_breakdown=method_breakdown,
        top_notes=top_notes,
        top_creators=top_creators,
        ledger_rows=ledger_rows,
        count=count,
        q=q,
        method_filter=cleaned_method,
        page=page,
        total_pages=total_pages,
    )
