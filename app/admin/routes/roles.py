from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select

from app.admin.dependencies import AdminDB
from app.admin.forms import form_values, validate_form
from app.admin.services.common import find_or_404, list_page
from app.admin.services.roles import authorize_role, delete_role, save_role
from app.admin.templating import redirect, render
from app.models import Permission, Role
from app.permissions.dependencies import require_permission
from app.permissions.policies import SYSTEM_ROLES
from app.schemas.admin import RoleInput

router = APIRouter(prefix="/roles")


@router.get("", name="admin_roles", dependencies=[Depends(require_permission("roles:read"))])
async def roles(
    request: Request,
    db: AdminDB,
    q: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1),
):
    records, pages, count = await list_page(
        db, Role, [Role.name, Role.display_name, Role.description], q, page
    )
    return render(
        request,
        "roles.html",
        title="Roles",
        active_page="roles",
        roles=records,
        count=count,
        page=page,
        pages=pages,
        q=q,
        system_roles=SYSTEM_ROLES,
    )


async def role_form(request, db, values, role=None, errors=None, status_code=200):
    permissions = (
        await db.scalars(select(Permission).order_by(Permission.module, Permission.name))
    ).all()
    values["permission_ids"] = [str(pk) for pk in values.get("permission_ids", [])]
    return render(
        request,
        "role_form.html",
        title="Edit role" if role else "Create role",
        active_page="roles",
        target=role,
        permissions=permissions,
        values=values,
        errors=errors or {},
        status_code=status_code,
    )


@router.get(
    "/create", name="admin_role_create", dependencies=[Depends(require_permission("roles:create"))]
)
async def create_page(request: Request, db: AdminDB):
    return await role_form(request, db, {"is_active": True})


async def submit_role(request, db, role=None):
    values = await form_values(
        request,
        checkboxes=("is_active", "is_default"),
        lists=("permission_ids",),
        nullable=("description",),
    )
    payload, errors = validate_form(RoleInput, values)
    status = 422
    role_id = role.id if role else None
    if not errors:
        try:
            await save_role(db, request.state.admin_user, payload, role)
            return redirect(request, "admin_roles", "Role and permissions saved.")
        except HTTPException as exc:
            if exc.status_code not in {400, 409}:
                raise
            errors, status = {"form": exc.detail}, exc.status_code
    if role_id is not None:
        role = await find_or_404(db, Role, role_id)
    return await role_form(request, db, values, role, errors, status)


@router.post(
    "/create",
    name="admin_role_create_submit",
    dependencies=[Depends(require_permission("roles:create"))],
)
async def create_submit(request: Request, db: AdminDB):
    return await submit_role(request, db)


@router.get(
    "/{role_id}/edit",
    name="admin_role_edit",
    dependencies=[Depends(require_permission("roles:update"))],
)
async def edit_page(request: Request, role_id: int, db: AdminDB):
    role = await find_or_404(db, Role, role_id)
    authorize_role(request.state.admin_user, "roles:update", role)
    values = {
        name: getattr(role, name)
        for name in ("display_name", "description", "is_active", "is_default")
    }
    values["permission_ids"] = [grant.id for grant in role.permissions]
    return await role_form(request, db, values, role)


@router.post(
    "/{role_id}/edit",
    name="admin_role_edit_submit",
    dependencies=[Depends(require_permission("roles:update"))],
)
async def edit_submit(request: Request, role_id: int, db: AdminDB):
    return await submit_role(request, db, await find_or_404(db, Role, role_id))


@router.post(
    "/{role_id}/delete",
    name="admin_role_delete",
    dependencies=[Depends(require_permission("roles:delete"))],
)
async def remove(request: Request, role_id: int, db: AdminDB):
    await delete_role(db, request.state.admin_user, await find_or_404(db, Role, role_id))
    return redirect(request, "admin_roles", "Role deleted.")
