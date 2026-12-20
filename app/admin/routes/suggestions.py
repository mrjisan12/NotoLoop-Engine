from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select, update

from app.admin.dependencies import AdminDB
from app.admin.services.common import commit, find_or_404, list_page
from app.admin.templating import redirect, render
from app.models import Suggestion
from app.permissions.dependencies import require_permission

router = APIRouter(prefix="/suggestions")


def _guard(action: str):
    return [Depends(require_permission(f"suggestions:{action}"))]


@router.get("", name="admin_suggestions", dependencies=_guard("read"))
async def index(
    request: Request,
    db: AdminDB,
    q: str = Query(default="", max_length=100),
    rating: str = Query(default="", max_length=10),
    status: str = Query(default="all", max_length=20),
    page: int = Query(default=1, ge=1),
):
    extra_filters = []
    rating_filter = int(rating) if rating.isdigit() and 1 <= int(rating) <= 5 else None
    if rating_filter is not None:
        extra_filters.append(Suggestion.rating == rating_filter)
    if status == "unread":
        extra_filters.append(Suggestion.is_read.is_(False))
    elif status == "read":
        extra_filters.append(Suggestion.is_read.is_(True))

    rows, total_pages, count = await list_page(
        db,
        Suggestion,
        (Suggestion.user_name, Suggestion.user_email, Suggestion.description),
        q,
        page,
        statement=select(Suggestion).order_by(
            Suggestion.is_read.asc(),
            Suggestion.created_at.desc(),
            Suggestion.id.desc(),
        ),
        extra_filters=tuple(extra_filters),
    )
    return render(
        request,
        "suggestions.html",
        rows=rows,
        count=count,
        q=q,
        rating_filter=rating_filter,
        status_filter=status,
        page=page,
        total_pages=total_pages,
        title="Suggestions Box",
        active_page="suggestions",
    )


@router.post("/{record_id}/toggle-read", name="admin_suggestions_toggle_read", dependencies=_guard("update"))
async def toggle_read(request: Request, db: AdminDB, record_id: int):
    record = await find_or_404(db, Suggestion, record_id)
    record.is_read = not record.is_read
    await commit(db, "Could not update suggestion status.")
    return redirect(
        request,
        "admin_suggestions",
        f"Suggestion #{record.id} marked as {'read' if record.is_read else 'unread'}.",
    )


@router.post("/mark-all-read", name="admin_suggestions_mark_all_read", dependencies=_guard("update"))
async def mark_all_read(request: Request, db: AdminDB):
    await db.execute(
        update(Suggestion).where(Suggestion.is_read.is_(False)).values(is_read=True)
    )
    await commit(db, "Could not mark suggestions as read.")
    return redirect(request, "admin_suggestions", "All suggestions marked as read.")


@router.post("/{record_id}/delete", name="admin_suggestions_delete", dependencies=_guard("delete"))
async def delete_record(request: Request, db: AdminDB, record_id: int):
    record = await find_or_404(db, Suggestion, record_id)
    await db.delete(record)
    await commit(db, "Could not delete suggestion.")
    return redirect(request, "admin_suggestions", "Suggestion deleted.")
