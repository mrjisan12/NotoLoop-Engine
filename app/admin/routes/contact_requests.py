from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select, update

from app.admin.dependencies import AdminDB
from app.admin.services.common import commit, find_or_404, list_page
from app.admin.templating import redirect, render
from app.models import ContactRequest
from app.permissions.dependencies import require_permission

router = APIRouter(prefix="/contact-requests")


def _guard(action: str):
    return [Depends(require_permission(f"contact_requests:{action}"))]


@router.get("", name="admin_contact_requests", dependencies=_guard("read"))
async def index(
    request: Request,
    db: AdminDB,
    q: str = Query(default="", max_length=100),
    status: str = Query(default="all", max_length=20),
    page: int = Query(default=1, ge=1),
):
    extra_filters = []
    if status == "unread":
        extra_filters.append(ContactRequest.is_read.is_(False))
    elif status == "read":
        extra_filters.append(ContactRequest.is_read.is_(True))

    rows, total_pages, count = await list_page(
        db,
        ContactRequest,
        (ContactRequest.name, ContactRequest.email, ContactRequest.query),
        q,
        page,
        statement=select(ContactRequest).order_by(
            ContactRequest.is_read.asc(),
            ContactRequest.created_at.desc(),
            ContactRequest.id.desc(),
        ),
        extra_filters=tuple(extra_filters),
    )
    return render(
        request,
        "contact_requests.html",
        rows=rows,
        count=count,
        q=q,
        status_filter=status,
        page=page,
        total_pages=total_pages,
        title="Contact Requests",
        active_page="contact_requests",
    )


@router.post("/{record_id}/toggle-read", name="admin_contact_requests_toggle", dependencies=_guard("update"))
async def toggle_read(request: Request, db: AdminDB, record_id: int):
    record = await find_or_404(db, ContactRequest, record_id)
    record.is_read = not record.is_read
    record.read_at = datetime.now(UTC) if record.is_read else None
    await commit(db, "Could not update contact request status.")
    return redirect(
        request,
        "admin_contact_requests",
        f"Contact request #{record.id} marked as {'read' if record.is_read else 'unread'}.",
    )


@router.post("/mark-all-read", name="admin_contact_requests_mark_all_read", dependencies=_guard("update"))
async def mark_all_read(request: Request, db: AdminDB):
    await db.execute(
        update(ContactRequest)
        .where(ContactRequest.is_read.is_(False))
        .values(is_read=True, read_at=datetime.now(UTC))
    )
    await commit(db, "Could not mark contact requests as read.")
    return redirect(request, "admin_contact_requests", "All contact requests marked as read.")


@router.post("/{record_id}/delete", name="admin_contact_requests_delete", dependencies=_guard("delete"))
async def delete_record(request: Request, db: AdminDB, record_id: int):
    record = await find_or_404(db, ContactRequest, record_id)
    await db.delete(record)
    await commit(db, "Could not delete contact request.")
    return redirect(request, "admin_contact_requests", "Contact request deleted.")
