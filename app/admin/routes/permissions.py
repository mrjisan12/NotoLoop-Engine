from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.admin.dependencies import AdminDB
from app.admin.forms import form_values, validate_form
from app.admin.services.common import commit, find_or_404, list_page
from app.admin.services.permissions import delete_permission, save_permission
from app.admin.templating import redirect, render
from app.models import Permission
from app.permissions.catalog import discover_permissions, sync_permissions
from app.permissions.dependencies import require_permission
from app.schemas.admin import PermissionInput

router = APIRouter(prefix="/permissions")


@router.get(
    "", name="admin_permissions", dependencies=[Depends(require_permission("permissions:read"))]
)
async def permissions(
    request: Request,
    db: AdminDB,
    q: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1),
):
    records, pages, count = await list_page(
        db, Permission, [Permission.name, Permission.display_name, Permission.module], q, page
    )
    return render(
        request,
        "permissions.html",
        title="Permissions",
        active_page="permissions",
        permissions=records,
        count=count,
        page=page,
        pages=pages,
        q=q,
    )


@router.post(
    "/refresh",
    name="admin_permissions_refresh",
    dependencies=[Depends(require_permission("permissions:refresh"))],
)
async def refresh(request: Request, db: AdminDB):
    catalog = discover_permissions(request.app)
    added = await sync_permissions(db, catalog.values())
    await commit(db)
    return redirect(
        request,
        "admin_permissions",
        f"Permissions refreshed: {len(added)} new, {len(catalog)} discovered. Role assignments preserved.",
    )


@router.get(
    "/create",
    name="admin_permission_create",
    dependencies=[Depends(require_permission("permissions:create"))],
)
async def create_page(request: Request):
    return render(
        request,
        "permission_form.html",
        title="Create permission",
        active_page="permissions",
        target=None,
    )


async def submit_permission(request, db, permission=None):
    values = await form_values(request)
    payload, errors = validate_form(PermissionInput, values)
    status = 422
    permission_id = permission.id if permission else None
    if not errors:
        try:
            await save_permission(db, request.state.admin_user, payload, permission)
            return redirect(request, "admin_permissions", "Permission saved.")
        except HTTPException as exc:
            if exc.status_code not in {400, 409}:
                raise
            errors, status = {"form": exc.detail}, exc.status_code
    if permission_id is not None:
        permission = await find_or_404(db, Permission, permission_id)
    return render(
        request,
        "permission_form.html",
        title="Edit permission" if permission else "Create permission",
        active_page="permissions",
        target=permission,
        values=values,
        errors=errors,
        status_code=status,
    )


@router.post(
    "/create",
    name="admin_permission_create_submit",
    dependencies=[Depends(require_permission("permissions:create"))],
)
async def create_submit(request: Request, db: AdminDB):
    return await submit_permission(request, db)


@router.get(
    "/{permission_id}/edit",
    name="admin_permission_edit",
    dependencies=[Depends(require_permission("permissions:update"))],
)
async def edit_page(request: Request, permission_id: int, db: AdminDB):
    permission = await find_or_404(db, Permission, permission_id)
    values = {name: getattr(permission, name) for name in ("name", "display_name", "module")}
    return render(
        request,
        "permission_form.html",
        title="Edit permission",
        active_page="permissions",
        target=permission,
        values=values,
    )


@router.post(
    "/{permission_id}/edit",
    name="admin_permission_edit_submit",
    dependencies=[Depends(require_permission("permissions:update"))],
)
async def edit_submit(request: Request, permission_id: int, db: AdminDB):
    return await submit_permission(request, db, await find_or_404(db, Permission, permission_id))


@router.post(
    "/{permission_id}/delete",
    name="admin_permission_delete",
    dependencies=[Depends(require_permission("permissions:delete"))],
)
async def remove(request: Request, permission_id: int, db: AdminDB):
    await delete_permission(db, await find_or_404(db, Permission, permission_id))
    return redirect(request, "admin_permissions", "Permission deleted.")
