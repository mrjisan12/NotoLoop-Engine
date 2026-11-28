from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from starlette.datastructures import UploadFile

from app.admin.dependencies import AdminDB, CurrentAdmin, Storage
from app.admin.forms import form_values, validate_form
from app.admin.services.common import find_or_404
from app.admin.services.setup import profile_choice_context
from app.admin.services.users import (
    approve_user_profile,
    authorize_target,
    delete_user,
    list_users,
    save_profile,
    save_user,
)
from app.admin.templating import redirect, render
from app.core.config import settings
from app.models import Role, User, UserStatus
from app.permissions.dependencies import require_permission
from app.permissions.policies import can_admin, is_super_admin
from app.schemas.admin import AdminUserInput
from app.schemas.auth import ProfileInput

router = APIRouter(prefix="/users")


@router.get("", name="admin_users", dependencies=[Depends(require_permission("users:read"))])
async def users(
    request: Request,
    db: AdminDB,
    q: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1),
):
    records, pages, count = await list_users(db, q, page)
    return render(
        request,
        "users.html",
        title="Users",
        active_page="users",
        users=records,
        count=count,
        q=q,
        page=page,
        pages=pages,
    )


async def user_form(request, db, values, user=None, errors=None, status_code=200):
    roles = (await db.scalars(select(Role).order_by(Role.display_name))).all()
    safe_values = {key: value for key, value in values.items() if key != "password"}
    safe_values["role_ids"] = [str(role_id) for role_id in values.get("role_ids", [])]
    return render(
        request,
        "user_form.html",
        title="Edit user" if user else "Create user",
        active_page="users",
        target=user,
        roles=roles,
        statuses=list(UserStatus),
        values=safe_values,
        errors=errors or {},
        status_code=status_code,
    )


@router.get(
    "/create", name="admin_user_create", dependencies=[Depends(require_permission("users:create"))]
)
async def create_page(request: Request, db: AdminDB):
    values = {"status": "active", "is_active": True}
    if not is_super_admin(request.state.admin_user):
        role = await db.scalar(select(Role).where(Role.name == "student", Role.is_active.is_(True)))
        values["role_ids"] = [role.id] if role else []
    return await user_form(request, db, values)


async def submit_user(request, actor, db, user=None):
    user_id = user.id if user is not None else None
    values = await form_values(
        request, checkboxes=("is_active",), lists=("role_ids",), nullable=("phone_no", "password")
    )
    payload, errors = validate_form(AdminUserInput, values)
    status = 422
    if not errors:
        try:
            await save_user(db, actor, payload, user)
            message = "User created successfully." if user is None else "User updated successfully."
            return redirect(request, "admin_users", message)
        except HTTPException as exc:
            if exc.status_code not in {400, 409}:
                raise
            errors, status = {"form": exc.detail}, exc.status_code
    # A duplicate rollback expires ORM attributes; reload before rendering.
    if user_id is not None:
        user = await find_or_404(db, User, user_id)
    return await user_form(request, db, values, user, errors, status)


@router.post(
    "/create",
    name="admin_user_create_submit",
    dependencies=[Depends(require_permission("users:create"))],
)
async def create_submit(request: Request, actor: CurrentAdmin, db: AdminDB):
    return await submit_user(request, actor, db)


@router.get(
    "/{user_id}/edit",
    name="admin_user_edit",
    dependencies=[Depends(require_permission("users:update"))],
)
async def edit_page(request: Request, user_id: int, actor: CurrentAdmin, db: AdminDB):
    user = await find_or_404(db, User, user_id)
    authorize_target(actor, "users:update", user)
    values = {
        name: getattr(user, name)
        for name in ("full_name", "username", "email", "phone_no", "status", "is_active")
    }
    values["role_ids"] = [role.id for role in user.roles]
    return await user_form(request, db, values, user)


@router.post(
    "/{user_id}/edit",
    name="admin_user_edit_submit",
    dependencies=[Depends(require_permission("users:update"))],
)
async def edit_submit(request: Request, user_id: int, actor: CurrentAdmin, db: AdminDB):
    user = await find_or_404(db, User, user_id)
    authorize_target(actor, "users:update", user)
    return await submit_user(request, actor, db, user)


@router.post(
    "/{user_id}/delete",
    name="admin_user_delete",
    dependencies=[Depends(require_permission("users:delete"))],
)
async def remove(request: Request, user_id: int, actor: CurrentAdmin, db: AdminDB):
    await delete_user(db, actor, await find_or_404(db, User, user_id))
    return redirect(request, "admin_users", "User deleted.")


async def profile_form(request, db, storage, user, values, *, errors=None, status_code=200):
    return render(
        request,
        "profile_form.html",
        title="Student profile",
        active_page="users",
        target=user,
        values=values,
        profile_photo_url=storage.url(user.profile.profile_photo if user.profile else None),
        photo_max_mb=f"{settings.PROFILE_PHOTO_MAX_BYTES / (1024 * 1024):g}",
        **await profile_choice_context(db, values),
        errors=errors or {},
        status_code=status_code,
    )


@router.get(
    "/{user_id}/profile",
    name="admin_user_profile",
    dependencies=[Depends(require_permission("profiles:update"))],
)
async def profile_page(
    request: Request, user_id: int, actor: CurrentAdmin, db: AdminDB, storage: Storage
):
    user = await find_or_404(db, User, user_id)
    authorize_target(actor, "profiles:update", user)
    if user.profile is None and not can_admin(actor, "profiles:create", user):
        raise HTTPException(403, "You do not have permission to create this profile")
    values = (
        {name: getattr(user.profile, name) for name in ProfileInput.model_fields}
        if user.profile
        else {}
    )
    return await profile_form(request, db, storage, user, values)


@router.post(
    "/{user_id}/profile",
    name="admin_user_profile_submit",
    dependencies=[Depends(require_permission("profiles:update"))],
)
async def profile_submit(
    request: Request, user_id: int, actor: CurrentAdmin, db: AdminDB, storage: Storage
):
    user = await find_or_404(db, User, user_id)
    authorize_target(actor, "profiles:update", user)
    values = await form_values(request, nullable=tuple(ProfileInput.model_fields))
    photo = values.pop("profile_photo", None)
    if photo == "":
        photo = None
    payload, errors = validate_form(ProfileInput, values)
    if photo is not None and not isinstance(photo, UploadFile):
        errors["profile_photo"] = "Choose an image file using the Profile Photo input."
    status = 422
    try:
        if not errors:
            try:
                upload = photo if isinstance(photo, UploadFile) and photo.filename else None
                await save_profile(db, actor, user, payload, photo=upload, storage=storage)
                return redirect(request, "admin_users", "Profile updated.")
            except HTTPException as exc:
                if exc.status_code not in {400, 409, 413, 422}:
                    raise
                errors, status = {"form": exc.detail}, exc.status_code
    finally:
        if isinstance(photo, UploadFile):
            await photo.close()
    user = await find_or_404(db, User, user_id)
    return await profile_form(request, db, storage, user, values, errors=errors, status_code=status)


@router.post(
    "/{user_id}/approve-profile",
    name="admin_user_approve_profile",
    dependencies=[Depends(require_permission("profiles:update"))],
)
async def approve_profile(request: Request, user_id: int, actor: CurrentAdmin, db: AdminDB):
    user = await find_or_404(db, User, user_id)
    await approve_user_profile(db, actor, user)
    return redirect(request, "admin_users", "Student profile approved.")
