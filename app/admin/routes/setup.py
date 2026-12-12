import io
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
import httpx
from sqlalchemy import select
from starlette.datastructures import Headers, UploadFile

from app.admin.dependencies import AdminDB, CurrentAdmin, Storage
from app.admin.forms import form_values, validate_form
from app.admin.services.common import commit, find_or_404, list_page
from app.admin.services.setup import (
    LOGO_MAX_BYTES,
    RESOURCES,
    delete_setup_record,
    save_setup_record,
    search_options,
)
from app.admin.templating import redirect, render
from app.core.cache import response_cache
from app.models import DocumentType, Institution, ReferralCode, StudyLevel
from app.permissions.dependencies import require_permission
from app.permissions.policies import can_admin

router = APIRouter(prefix="/setup")


def resource_router(resource):
    """Use the same CRUD flow for each of the three setup menus."""
    routes = APIRouter(prefix=f"/{resource.path}")
    route_name = f"admin_{resource.key}"

    def guard(action):
        return [Depends(require_permission(f"{resource.key}:{action}"))]

    async def form_page(request, db, values, record=None, errors=None, status_code=200):
        study_levels = (
            (
                await db.scalars(
                    select(StudyLevel).order_by(StudyLevel.sort_order.asc(), StudyLevel.name.asc())
                )
            ).all()
            if resource.key == "institutions"
            else []
        )
        return render(
            request,
            "setup_form.html",
            resource=resource,
            target=record,
            study_levels=study_levels,
            title=f"{'Edit' if record else 'Create'} {resource.singular}",
            active_page=resource.key,
            values=values,
            errors=errors or {},
            status_code=status_code,
            logo_url=request.app.state.file_storage.url(record.logo)
            if record is not None and resource.key == "institutions"
            else None,
            logo_max_mb=f"{LOGO_MAX_BYTES / (1024 * 1024):g}",
        )

    async def submit(request, db, storage, record=None):
        checkboxes = (
            ("is_active", "is_popular", "is_verified")
            if resource.key == "institutions"
            else ("is_active",)
        )
        nullable = (
            ("slug", "short_name", "category", "location")
            if resource.key == "institutions"
            else ("subtitle", "badge")
            if resource.key == "study_levels"
            else ("slug", "description")
            if resource.key == "document_types"
            else ("description", "max_uses")
            if resource.key == "referral_codes"
            else ()
        )
        values = await form_values(request, checkboxes=checkboxes, nullable=nullable)
        logo = values.pop("logo", None) if resource.key == "institutions" else None
        logo_url_input = (
            str(values.pop("logo_url", "") or "").strip()
            if resource.key == "institutions"
            else ""
        )
        payload, errors = validate_form(resource.schema, values)
        if logo not in (None, "") and not isinstance(logo, UploadFile):
            errors["logo"] = "Choose an image file using the Logo input."
        if logo_url_input and not (
            logo_url_input.startswith("http://") or logo_url_input.startswith("https://")
        ):
            errors["logo"] = "Paste a valid http:// or https:// image URL."
        status = 422
        record_id = record.id if record else None
        downloaded_logo: UploadFile | None = None
        try:
            if not errors:
                try:
                    upload = logo if isinstance(logo, UploadFile) and logo.filename else None
                    if upload is None and logo_url_input:
                        try:
                            async with httpx.AsyncClient(
                                timeout=10.0,
                                follow_redirects=True,
                                headers={
                                    "User-Agent": (
                                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                                        "Chrome/131.0.0.0 Safari/537.36"
                                    ),
                                    "Accept": "image/avif,image/webp,image/png,image/jpeg,*/*;q=0.8",
                                },
                            ) as client:
                                resp = await client.get(logo_url_input)
                            if resp.status_code != 200:
                                raise HTTPException(
                                    422, f"Could not fetch image URL (HTTP {resp.status_code})."
                                )
                            if len(resp.content) > LOGO_MAX_BYTES:
                                raise HTTPException(
                                    413,
                                    f"Image exceeds {LOGO_MAX_BYTES / (1024 * 1024):g} MB limit.",
                                )
                            content_type = (
                                resp.headers.get("content-type", "image/png")
                                .split(";")[0]
                                .strip()
                                .lower()
                            )
                            if not content_type.startswith("image/"):
                                raise HTTPException(
                                    422, "The pasted URL did not return an image file."
                                )
                            ext = content_type.split("/")[-1].replace("jpeg", "jpg")
                            downloaded_logo = UploadFile(
                                file=io.BytesIO(resp.content),
                                filename=f"pasted-logo.{ext}",
                                headers=Headers({"content-type": content_type}),
                            )
                            upload = downloaded_logo
                        except httpx.HTTPError:
                            raise HTTPException(
                                422, "Unable to download image from the pasted URL."
                            ) from None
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
            if downloaded_logo is not None:
                await downloaded_logo.close()
        if record_id is not None:
            record = await find_or_404(db, resource.model, record_id)
        return await form_page(request, db, values, record, errors, status)

    @routes.get("", name=route_name, dependencies=guard("read"))
    async def index(
        request: Request,
        db: AdminDB,
        storage: Storage,
        q: str = Query(default="", max_length=100),
        status: str = Query(default="all", max_length=20),
        study_level_id: str = Query(default="", max_length=20),
        page: int = Query(default=1, ge=1),
    ):
        columns = [ReferralCode.code, ReferralCode.description] if resource.key == "referral_codes" else [resource.model.name]
        extra_filters = []
        study_levels = []
        parsed_study_level_id = int(study_level_id) if study_level_id.isdigit() else None
        if resource.key == "institutions":
            columns.extend([Institution.short_name, Institution.slug, Institution.location])
            study_levels = (
                await db.scalars(
                    select(StudyLevel).order_by(StudyLevel.sort_order.asc(), StudyLevel.name.asc())
                )
            ).all()
            if parsed_study_level_id is not None:
                extra_filters.append(Institution.study_level_id == parsed_study_level_id)
            if status == "pending":
                extra_filters.append(Institution.is_verified.is_(False))
            elif status == "verified":
                extra_filters.append(Institution.is_verified.is_(True))
            elif status == "inactive":
                extra_filters.append(Institution.is_active.is_(False))
            else:
                status = "all"
        elif resource.key == "study_levels":
            columns.append(StudyLevel.code)
        elif resource.key == "document_types":
            columns.extend([DocumentType.slug, DocumentType.description])
        records, pages, count = await list_page(
            db, resource.model, columns, q, page, extra_filters=extra_filters
        )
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
            status_filter=status,
            study_levels=study_levels,
            study_level_filter=parsed_study_level_id,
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
    async def create_page(request: Request, db: AdminDB):
        defaults = {"is_active": True}
        if resource.key == "institutions":
            defaults["is_verified"] = True
            defaults["is_popular"] = False
        elif resource.key in {"study_levels", "document_types"}:
            defaults["sort_order"] = 0
        elif resource.key == "referral_codes":
            defaults["bonus_amount"] = 0
        return await form_page(request, db, defaults)

    @routes.post("/create", name=f"{route_name}_create_submit", dependencies=guard("create"))
    async def create_submit(request: Request, db: AdminDB, storage: Storage):
        return await submit(request, db, storage)

    @routes.get("/{record_id}/edit", name=f"{route_name}_edit", dependencies=guard("update"))
    async def edit_page(request: Request, record_id: int, db: AdminDB):
        record = await find_or_404(db, resource.model, record_id)
        values = {name: getattr(record, name) for name in resource.schema.model_fields}
        return await form_page(request, db, values, record)

    @routes.post(
        "/{record_id}/edit", name=f"{route_name}_edit_submit", dependencies=guard("update")
    )
    async def edit_submit(request: Request, record_id: int, db: AdminDB, storage: Storage):
        return await submit(request, db, storage, await find_or_404(db, resource.model, record_id))

    if resource.key == "institutions":

        @routes.post(
            "/{record_id}/approve",
            name=f"{route_name}_approve",
            dependencies=guard("approve"),
        )
        async def approve(request: Request, record_id: int, db: AdminDB):
            record = await find_or_404(db, Institution, record_id)
            record.is_verified = True
            record.is_active = True
            await commit(db)
            response_cache.invalidate_prefix("academic:institutions", "resources:filters")
            return redirect(request, route_name, "Institution approved.")

    @routes.post("/{record_id}/delete", name=f"{route_name}_delete", dependencies=guard("delete"))
    async def delete(request: Request, record_id: int, db: AdminDB, storage: Storage):
        await delete_setup_record(
            db, resource, await find_or_404(db, resource.model, record_id), storage=storage
        )
        return redirect(request, route_name, f"{resource.singular.title()} deleted.")

    return routes


for resource in RESOURCES:
    router.include_router(resource_router(resource))
