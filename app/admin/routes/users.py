from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from starlette.datastructures import UploadFile

from app.admin.dependencies import AdminDB, AdminEmailSender, CurrentAdmin, Storage
from app.admin.forms import form_values, validate_form
from app.admin.services.common import find_or_404
from app.admin.services.setup import profile_choice_context
from app.admin.services.users import (
    approve_user_profile,
    authorize_target,
    delete_user,
    list_users,
    reject_user_profile,
    save_profile,
    save_user,
)
from app.admin.templating import redirect, render
from app.core.config import settings
from app.models import Role, User, UserStatus
from app.permissions.dependencies import require_permission
from app.permissions.policies import can_admin, is_super_admin
from app.schemas.admin import AdminProfileInput, AdminUserInput
from app.services.profile_completion import compute_profile_completion

router = APIRouter(prefix="/users")


@router.get("", name="admin_users", dependencies=[Depends(require_permission("users:read"))])
async def users(
    request: Request,
    db: AdminDB,
    storage: Storage,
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
        storage=storage,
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
        completion=compute_profile_completion(user),
        payout_methods=("bKash", "Nagad", "Bank Account"),
        profile_photo_url=storage.url(user.profile.profile_photo if user.profile else None),
        store_banner_url=storage.url(user.profile.store_banner if user.profile else None),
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
        {name: getattr(user.profile, name) for name in AdminProfileInput.model_fields}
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
    raw_form = await request.form()
    is_full_form = "_profile_form" in raw_form
    checkbox_fields = ("has_store", "is_store_verified") if is_full_form else ()
    nullable_fields = tuple(
        field for field in AdminProfileInput.model_fields if field not in {"has_store", "is_store_verified"}
    )
    values = await form_values(request, checkboxes=checkbox_fields, nullable=nullable_fields)
    values.pop("_profile_form", None)
    photo = values.pop("profile_photo", None)
    if photo == "":
        photo = None
    banner = values.pop("store_banner", None)
    if banner == "":
        banner = None
    payload, errors = validate_form(AdminProfileInput, values)
    if photo is not None and not isinstance(photo, UploadFile):
        errors["profile_photo"] = "Choose an image file using the Profile Photo input."
    if banner is not None and not isinstance(banner, UploadFile):
        errors["store_banner"] = "Choose an image file using the Store Banner input."
    status = 422
    try:
        if not errors:
            try:
                upload_photo = photo if isinstance(photo, UploadFile) and photo.filename else None
                upload_banner = banner if isinstance(banner, UploadFile) and banner.filename else None
                await save_profile(
                    db,
                    actor,
                    user,
                    payload,
                    photo=upload_photo,
                    banner=upload_banner,
                    storage=storage,
                )
                return redirect(request, "admin_user_profile", "Profile updated.", user_id=user.id)
            except HTTPException as exc:
                if exc.status_code not in {400, 409, 413, 422}:
                    raise
                errors, status = {"form": exc.detail}, exc.status_code
    finally:
        if isinstance(photo, UploadFile):
            await photo.close()
        if isinstance(banner, UploadFile):
            await banner.close()
    user = await find_or_404(db, User, user_id)
    return await profile_form(request, db, storage, user, values, errors=errors, status_code=status)


@router.post(
    "/{user_id}/approve-profile",
    name="admin_user_approve_profile",
    dependencies=[Depends(require_permission("profiles:update"))],
)
async def approve_profile(
    request: Request,
    user_id: int,
    actor: CurrentAdmin,
    db: AdminDB,
    email_sender: AdminEmailSender,
):
    user = await find_or_404(db, User, user_id)
    sent = await approve_user_profile(db, actor, user, email_sender=email_sender)
    message = (
        "Student profile approved and notification email sent."
        if sent
        else "Student profile approved, but notification email failed to send."
    )
    return redirect(request, "admin_user_profile", message, user_id=user.id)


@router.post(
    "/{user_id}/reject-profile",
    name="admin_user_reject_profile",
    dependencies=[Depends(require_permission("profiles:update"))],
)
async def reject_profile(
    request: Request,
    user_id: int,
    actor: CurrentAdmin,
    db: AdminDB,
    email_sender: AdminEmailSender,
):
    user = await find_or_404(db, User, user_id)
    values = await form_values(request, nullable=("reason",))
    sent = await reject_user_profile(
        db, actor, user, values.get("reason"), email_sender=email_sender
    )
    message = (
        "Profile marked for changes and student notified by email."
        if sent
        else "Profile marked for changes, but notification email failed to send."
    )
    return redirect(request, "admin_user_profile", message, user_id=user.id)
