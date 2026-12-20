from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.admin.dependencies import AdminDB, Storage
from app.admin.services.common import PAGE_SIZE, commit, find_or_404
from app.admin.templating import redirect, render
from app.models import User, WithdrawalRequest, WithdrawalStatus
from app.permissions.dependencies import require_permission
from app.services.storage import delete_image, store_image

router = APIRouter(
    prefix="/withdrawals", dependencies=[Depends(require_permission("withdrawals:read"))]
)


@router.get("", name="admin_withdrawals")
async def withdrawals_list(
    request: Request,
    db: AdminDB,
    storage: Storage,
    q: str = Query(default="", max_length=100),
    status: str = Query(default="", max_length=40),
    page: int = Query(default=1, ge=1),
):
    filters = []
    cleaned_q = q.strip()
    if cleaned_q:
        pattern = f"%{cleaned_q}%"
        search_clauses = [
            WithdrawalRequest.reference_code.ilike(pattern),
            WithdrawalRequest.payout_method.ilike(pattern),
            WithdrawalRequest.payout_account.ilike(pattern),
            WithdrawalRequest.student_note.ilike(pattern),
            WithdrawalRequest.admin_note.ilike(pattern),
            WithdrawalRequest.user.has(
                or_(
                    User.full_name.ilike(pattern),
                    User.username.ilike(pattern),
                    User.email.ilike(pattern),
                )
            ),
        ]
        numeric_q = cleaned_q.lstrip("#")
        if numeric_q.isdigit():
            search_clauses.append(WithdrawalRequest.id == int(numeric_q))
        filters.append(or_(*search_clauses))
    if status:
        filters.append(WithdrawalRequest.status == status)

    count = int((await db.scalar(select(func.count(WithdrawalRequest.id)).where(*filters))) or 0)
    pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)

    stmt = (
        select(WithdrawalRequest)
        .options(selectinload(WithdrawalRequest.user))
        .where(*filters)
        .order_by(WithdrawalRequest.created_at.desc(), WithdrawalRequest.id.desc())
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
    )
    rows = list((await db.scalars(stmt)).all())
    items = [
        {
            "row": row,
            "proof_url": storage.url(row.proof_image_key) if row.proof_image_key else None,
        }
        for row in rows
    ]
    return render(
        request,
        "withdrawals.html",
        title="Withdrawals",
        active_page="withdrawals",
        items=items,
        count=count,
        page=page,
        pages=pages,
        q=cleaned_q,
        status_filter=status,
        statuses=[s.value for s in WithdrawalStatus],
    )


@router.get("/{withdrawal_id}", name="admin_withdrawal_detail")
async def withdrawal_detail(
    request: Request,
    withdrawal_id: int,
    db: AdminDB,
    storage: Storage,
):
    stmt = (
        select(WithdrawalRequest)
        .options(selectinload(WithdrawalRequest.user).selectinload(User.profile))
        .where(WithdrawalRequest.id == withdrawal_id)
    )
    row = await db.scalar(stmt)
    if row is None:
        raise HTTPException(status_code=404, detail="Withdrawal request not found.")

    proof_url = storage.url(row.proof_image_key) if row.proof_image_key else None
    return render(
        request,
        "withdrawal_detail.html",
        title=f"Withdrawal {row.reference_code}",
        active_page="withdrawals",
        withdrawal=row,
        proof_url=proof_url,
        statuses=[s.value for s in WithdrawalStatus],
    )


@router.post(
    "/{withdrawal_id}/update",
    name="admin_withdrawals_update",
    dependencies=[Depends(require_permission("withdrawals:update"))],
)
async def update_withdrawal(
    request: Request,
    withdrawal_id: int,
    db: AdminDB,
    storage: Storage,
    status: str = Form(...),
    admin_note: str = Form(default=""),
    proof: UploadFile | None = File(default=None),
):
    row = await find_or_404(db, WithdrawalRequest, withdrawal_id)
    valid_statuses = {s.value for s in WithdrawalStatus}
    if status not in valid_statuses:
        return redirect(
            request,
            "admin_withdrawal_detail",
            "Invalid withdrawal status.",
            withdrawal_id=row.id,
        )

    old_proof = row.proof_image_key
    new_proof: str | None = None
    if proof is not None and proof.filename:
        try:
            new_proof = await store_image(
                storage,
                proof,
                "withdrawal_proof",
                max_bytes=5 * 1024 * 1024,
                label="proof image",
                owner_id=row.user_id,
            )
            row.proof_image_key = new_proof
        finally:
            await proof.close()

    row.status = status
    row.admin_note = admin_note.strip() or None
    try:
        await commit(db)
    except BaseException:
        if new_proof:
            await delete_image(storage, new_proof, "withdrawal_proof", owner_id=row.user_id)
        raise

    if new_proof and old_proof and old_proof != new_proof:
        await delete_image(storage, old_proof, "withdrawal_proof", owner_id=row.user_id)

    return redirect(
        request,
        "admin_withdrawal_detail",
        f"Withdrawal {row.reference_code} updated to {status}.",
        withdrawal_id=row.id,
    )
