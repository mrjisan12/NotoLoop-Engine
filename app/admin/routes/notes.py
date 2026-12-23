import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.admin.dependencies import AdminDB, CurrentAdmin, Storage
from app.admin.services.common import PAGE_SIZE, commit, find_or_404
from app.admin.templating import redirect, render
from app.core.cache import response_cache
from app.models import ResourceStatus, StoreResource, User
from app.permissions.dependencies import require_permission
from app.repositories.users import get_user
from app.services.notifications import add_notification
from app.services.profile_completion import compute_profile_completion

router = APIRouter(prefix="/notes", dependencies=[Depends(require_permission("notes:read"))])


def _parse_json_list(raw: str | None) -> list[str]:
    if not raw or not raw.strip():
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    except (json.JSONDecodeError, TypeError):
        pass
    return []


@router.get("", name="admin_notes")
async def notes_list(
    request: Request,
    db: AdminDB,
    storage: Storage,
    q: str = Query(default="", max_length=100),
    status: str = Query(default="", max_length=30),
    page: int = Query(default=1, ge=1),
):
    filters = [StoreResource.deleted_at.is_(None)]
    cleaned_q = q.strip()
    if cleaned_q:
        pattern = f"%{cleaned_q}%"
        search_clauses = [
            StoreResource.title.ilike(pattern),
            StoreResource.course_code.ilike(pattern),
            StoreResource.course_name.ilike(pattern),
            StoreResource.doc_type.ilike(pattern),
            StoreResource.slug.ilike(pattern),
            StoreResource.seller.has(
                or_(User.full_name.ilike(pattern), User.username.ilike(pattern))
            ),
        ]
        numeric_q = cleaned_q.lstrip("#")
        if numeric_q.isdigit():
            search_clauses.append(StoreResource.id == int(numeric_q))
        filters.append(or_(*search_clauses))
    if status:
        filters.append(StoreResource.status == status)

    count = int((await db.scalar(select(func.count(StoreResource.id)).where(*filters))) or 0)
    pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)

    stmt = (
        select(StoreResource)
        .options(
            selectinload(StoreResource.seller).selectinload(User.profile),
            selectinload(StoreResource.institution),
        )
        .where(*filters)
        .order_by(StoreResource.created_at.desc(), StoreResource.id.desc())
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
    )
    rows = list((await db.scalars(stmt)).all())

    in_review_count = int(
        (
            await db.scalar(
                select(func.count(StoreResource.id)).where(
                    StoreResource.deleted_at.is_(None),
                    StoreResource.status == ResourceStatus.IN_REVIEW.value,
                )
            )
        )
        or 0
    )
    published_count = int(
        (
            await db.scalar(
                select(func.count(StoreResource.id)).where(
                    StoreResource.deleted_at.is_(None),
                    StoreResource.status == ResourceStatus.PUBLISHED.value,
                )
            )
        )
        or 0
    )

    notes_data = [
        {
            "note": n,
            "thumbnail_url": storage.url(n.thumbnail_key) if n.thumbnail_key else None,
        }
        for n in rows
    ]

    return render(
        request,
        "notes.html",
        title="Notes",
        active_page="notes",
        notes=notes_data,
        count=count,
        page=page,
        pages=pages,
        in_review_count=in_review_count,
        published_count=published_count,
        q=cleaned_q,
        status_filter=status,
        statuses=[s.value for s in ResourceStatus],
    )


@router.get("/{resource_id}", name="admin_note_detail")
async def note_detail(request: Request, resource_id: int, db: AdminDB, storage: Storage):
    stmt = (
        select(StoreResource)
        .options(
            selectinload(StoreResource.seller).selectinload(User.profile),
            selectinload(StoreResource.institution),
            selectinload(StoreResource.study_level),
            selectinload(StoreResource.subject),
        )
        .where(StoreResource.id == resource_id, StoreResource.deleted_at.is_(None))
    )
    resource = await db.scalar(stmt)
    if resource is None:
        raise HTTPException(404, "Note not found")

    thumbnail_url = storage.url(resource.thumbnail_key) if resource.thumbnail_key else None
    preview_urls = [
        url
        for key in _parse_json_list(resource.preview_pages)
        if (url := storage.url(key)) is not None
    ]
    whats_included = _parse_json_list(resource.whats_included)

    return render(
        request,
        "note_detail.html",
        title=f"Review · {resource.title}",
        active_page="notes",
        note=resource,
        thumbnail_url=thumbnail_url,
        preview_urls=preview_urls,
        whats_included=whats_included,
    )


@router.get("/{resource_id}/download", name="admin_note_download")
async def note_download(resource_id: int, db: AdminDB, storage: Storage):
    resource = await find_or_404(db, StoreResource, resource_id)
    if not resource.file_key:
        raise HTTPException(404, "No PDF file attached to this note")
    pdf_bytes = await storage.get(resource.file_key)
    if pdf_bytes is None:
        raise HTTPException(404, "PDF file not found in storage")
    filename = resource.file_original_name or f"{resource.slug}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/{resource_id}/decision",
    name="admin_notes_decision",
    dependencies=[Depends(require_permission("notes:update"))],
)
async def decide_note(
    request: Request,
    resource_id: int,
    db: AdminDB,
    actor: CurrentAdmin,
    action: str = Form(...),
    reason: str = Form(default=""),
    return_to: str = Form(default="list"),
):
    resource = await find_or_404(db, StoreResource, resource_id)
    now = datetime.now(UTC)
    if action == "approve":
        seller = await get_user(db, resource.seller_id)
        if seller is None or not (
            seller.is_profile_approved or compute_profile_completion(seller).is_complete
        ):
            msg = "Cannot approve note: the creator has not completed 100% of their profile yet."
            if return_to == "detail":
                return redirect(request, "admin_note_detail", msg, resource_id=resource.id)
            return redirect(request, "admin_notes", msg)
        resource.status = ResourceStatus.PUBLISHED.value
        resource.is_active = True
        resource.rejection_reason = None
        add_notification(
            db,
            user_id=resource.seller_id,
            kind="note_moderation",
            title="Note Approved & Published",
            message=f'Your study note "{resource.title}" has been approved and is now live.',
            link=f"/resources/{resource.slug}",
        )
    elif action == "unlist":
        resource.status = ResourceStatus.UNLISTED.value
    elif action == "reject":
        resource.status = ResourceStatus.REJECTED.value
        resource.rejection_reason = (
            reason.strip() or "Does not meet NotoLoop quality guidelines."
        )
        add_notification(
            db,
            user_id=resource.seller_id,
            kind="note_moderation",
            title="Note Needs Revision",
            message=f'Your note "{resource.title}" was returned: {resource.rejection_reason}',
            link="/account/my-resources",
        )
    else:
        raise HTTPException(422, "Invalid moderation action")

    resource.moderated_at = now
    resource.moderated_by_user_id = actor.id
    await commit(db)
    response_cache.invalidate_prefix("resources:", "stores:popular")
    if return_to == "detail":
        return redirect(
            request,
            "admin_note_detail",
            f"Note status updated to {resource.status}.",
            resource_id=resource.id,
        )
    return redirect(request, "admin_notes", f"Note status updated to {resource.status}.")
