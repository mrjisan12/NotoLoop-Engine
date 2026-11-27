from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile

from app.admin.dependencies import AdminDB, CurrentAdmin, Storage
from app.admin.forms import form_values, validate_form
from app.admin.services.common import find_or_404, list_page
from app.admin.services.setup import (
    LOGO_MAX_BYTES,
    RESOURCES,
    delete_setup_record,
    save_setup_record,
    search_options,
)
from app.admin.templating import redirect, render
from app.permissions.dependencies import require_permission
from app.permissions.policies import can_admin

router = APIRouter(prefix="/setup")


def resource_router(resource):
    """Use the same CRUD flow for each of the three setup menus."""
    routes = APIRouter(prefix=f"/{resource.path}")
    route_name = f"admin_{resource.key}"

    def guard(action):
        return [Depends(require_permission(f"{resource.key}:{action}"))]

    def form_page(request, values, record=None, errors=None, status_code=200):
        return render(
            request,
            "setup_form.html",
            resource=resource,
            target=record,
            title=f"{'Edit' if record else 'Create'} {resource.singular}",
            active_page=resource.key,
            values=values,
            errors=errors or {},
            status_code=status_code,
            logo_url=request.app.state.file_storage.url(record.logo)
            if record is not None and resource.key == "universities"
            else None,
            logo_max_mb=f"{LOGO_MAX_BYTES / (1024 * 1024):g}",
        )

    async def submit(request, db, storage, record=None):
        values = await form_values(request, checkboxes=("is_active",), nullable=("acronym",))
        logo = values.pop("logo", None) if resource.key == "universities" else None
        payload, errors = validate_form(resource.schema, values)
        if logo not in (None, "") and not isinstance(logo, UploadFile):
            errors["logo"] = "Choose an image file using the Logo input."
        status = 422
        record_id = record.id if record else None
        try:
            if not errors:
                try:
                    upload = logo if isinstance(logo, UploadFile) and logo.filename else None
                    await save_setup_record(
                        db, resource, payload, record, logo=upload, storage=storage
                    )
                    return redirect(request, route_name, f"{resource.singular.title()} saved.")
                except HTTPException as exc:
                    if exc.status_code not in {400, 409, 413, 422}:
                        raise
                    errors, status = {"form": exc.detail}, exc.status_code
        finally:
            if isinstance(logo, UploadFile):
                await logo.close()
        if record_id is not None:
            record = await find_or_404(db, resource.model, record_id)
        return form_page(request, values, record, errors, status)

    @routes.get("", name=route_name, dependencies=guard("read"))
    async def index(
        request: Request,
        db: AdminDB,
        storage: Storage,
        q: str = Query(default="", max_length=100),
        page: int = Query(default=1, ge=1),
    ):
        columns = [resource.model.name]
        if resource.key == "universities":
            columns.append(resource.model.acronym)
        records, pages, count = await list_page(db, resource.model, columns, q, page)
        return render(
            request,
            "setup_list.html",
            title=resource.title,
            resource=resource,
            active_page=resource.key,
            records=records,
            pages=pages,
            count=count,
            q=q,
            page=page,
            storage=storage,
        )

    @routes.get("/options", name=f"{route_name}_options")
    async def options(
        db: AdminDB,
        actor: CurrentAdmin,
        q: str = Query(default="", max_length=100),
        page: int = Query(default=1, ge=1),
    ):
        if not can_admin(actor, "profiles:update") and not can_admin(actor, f"{resource.key}:read"):
            raise HTTPException(403, "You do not have permission to view these options")
        return JSONResponse(
            await search_options(db, resource, q.strip(), page),
            headers={"Cache-Control": "no-store"},
        )

    @routes.get("/create", name=f"{route_name}_create", dependencies=guard("create"))
    async def create_page(request: Request):
        return form_page(request, {"is_active": True})

    @routes.post("/create", name=f"{route_name}_create_submit", dependencies=guard("create"))
    async def create_submit(request: Request, db: AdminDB, storage: Storage):
        return await submit(request, db, storage)

    @routes.get("/{record_id}/edit", name=f"{route_name}_edit", dependencies=guard("update"))
    async def edit_page(request: Request, record_id: int, db: AdminDB):
        record = await find_or_404(db, resource.model, record_id)
        values = {name: getattr(record, name) for name in resource.schema.model_fields}
        return form_page(request, values, record)

    @routes.post(
        "/{record_id}/edit", name=f"{route_name}_edit_submit", dependencies=guard("update")
    )
    async def edit_submit(request: Request, record_id: int, db: AdminDB, storage: Storage):
        return await submit(request, db, storage, await find_or_404(db, resource.model, record_id))

    @routes.post("/{record_id}/delete", name=f"{route_name}_delete", dependencies=guard("delete"))
    async def delete(request: Request, record_id: int, db: AdminDB, storage: Storage):
        await delete_setup_record(
            db, resource, await find_or_404(db, resource.model, record_id), storage=storage
        )
        return redirect(request, route_name, f"{resource.singular.title()} deleted.")

    return routes


for resource in RESOURCES:
    router.include_router(resource_router(resource))
