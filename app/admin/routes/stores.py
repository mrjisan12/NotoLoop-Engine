from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.admin.dependencies import AdminDB, Storage
from app.admin.services.common import PAGE_SIZE, commit, find_or_404
from app.admin.templating import redirect, render
from app.core.cache import response_cache
from app.core.config import settings
from app.models import User, UserProfile
from app.permissions.dependencies import require_permission

router = APIRouter(prefix="/stores", dependencies=[Depends(require_permission("stores:read"))])


@router.get("", name="admin_stores")
async def stores_list(
    request: Request,
    db: AdminDB,
    storage: Storage,
    q: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1),
):
    filters = [UserProfile.has_store.is_(True)]
    cleaned_q = q.strip()
    if cleaned_q:
        pattern = f"%{cleaned_q}%"
        search_clauses = [
            UserProfile.store_name.ilike(pattern),
            UserProfile.store_slug.ilike(pattern),
            UserProfile.institution_name.ilike(pattern),
            User.full_name.ilike(pattern),
            User.username.ilike(pattern),
            User.email.ilike(pattern),
        ]
        numeric_q = cleaned_q.lstrip("#")
        if numeric_q.isdigit():
            search_clauses.append(User.id == int(numeric_q))
        filters.append(or_(*search_clauses))

    count = int(
        (
            await db.scalar(
                select(func.count(User.id))
                .join(UserProfile, UserProfile.user_id == User.id)
                .where(*filters)
            )
        )
        or 0
    )
    pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
    stmt = (
        select(User)
        .join(UserProfile, UserProfile.user_id == User.id)
        .options(selectinload(User.profile).selectinload(UserProfile.institution))
        .where(*filters)
        .order_by(User.created_at.desc(), User.id.desc())
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
    )
    rows = list((await db.scalars(stmt)).all())
    frontend_origin = (
        settings.CORS_ORIGINS[0] if settings.CORS_ORIGINS else "http://localhost:3000"
    ).rstrip("/")
    return render(
        request,
        "stores.html",
        title="Stores",
        active_page="stores",
        stores=rows,
        count=count,
        page=page,
        pages=pages,
        q=cleaned_q,
        storage=storage,
        frontend_origin=frontend_origin,
    )


@router.post(
    "/{user_id}/toggle-visibility",
    name="admin_stores_toggle_visibility",
    dependencies=[Depends(require_permission("stores:update"))],
)
async def toggle_store_visibility(request: Request, user_id: int, db: AdminDB):
    user = await find_or_404(db, User, user_id)
    if user.profile is None or not user.profile.has_store:
        return redirect(request, "admin_stores", "User does not have an active store.")
    user.profile.is_store_published = not user.profile.is_store_published
    await commit(db)
    response_cache.invalidate_prefix("stores:popular", "resources:")
    state = "published" if user.profile.is_store_published else "unpublished"
    return redirect(request, "admin_stores", f"Store '{user.profile.store_name}' {state}.")
