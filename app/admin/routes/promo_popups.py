from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from starlette.datastructures import UploadFile

from app.admin.dependencies import AdminDB, Storage
from app.admin.forms import form_values, validate_form
from app.admin.services.common import commit, find_or_404, list_page
from app.admin.templating import redirect, render
from app.core.cache import response_cache
from app.models import PromoPopup
from app.permissions.dependencies import require_permission
from app.schemas.promo import PromoPopupInput
from app.services.storage import store_image

router = APIRouter(prefix="/promo-popups")

PROMO_IMAGE_MAX_BYTES = 5 * 1024 * 1024  # 5 MB


def _guard(action: str):
    return [Depends(require_permission(f"promo_popups:{action}"))]


async def _form_page(
    request: Request,
    values: dict,
    record: PromoPopup | None = None,
    errors: dict | None = None,
    status_code: int = 200,
):
    return render(
        request,
        "promo_popup_form.html",
        target=record,
        title=f"{'Edit' if record else 'Create'} promo popup",
        active_page="promo_popups",
        values=values,
        errors=errors or {},
        status_code=status_code,
        image_url=request.app.state.file_storage.url(record.image) if record is not None else None,
        image_max_mb=f"{PROMO_IMAGE_MAX_BYTES / (1024 * 1024):g}",
    )


async def _submit(
    request: Request,
    db: AdminDB,
    storage: Storage,
    record: PromoPopup | None = None,
):
    values = await form_values(request, checkboxes=("is_active",), nullable=("link",))
    image_file = values.pop("image", None)
    payload, errors = validate_form(PromoPopupInput, values)

    upload = image_file if isinstance(image_file, UploadFile) and image_file.filename else None
    if image_file not in (None, "") and not isinstance(image_file, UploadFile):
        errors["image"] = "Choose an image file using the Image input."
    if record is None and upload is None and "image" not in errors:
        errors["image"] = "Please upload a promotional popup image."

    status = 422
    record_id = record.id if record else None
    try:
        if not errors:
            assert payload is not None
            try:
                old_image_key = record.image if record else None
                new_image_key = old_image_key
                if upload is not None:
                    new_image_key = await store_image(
                        storage,
                        upload,
                        "promo_popup",
                        max_bytes=PROMO_IMAGE_MAX_BYTES,
                        label="Promo image",
                    )

                if record is None:
                    assert new_image_key is not None
                    record = PromoPopup(
                        title=payload.title,
                        link=payload.link,
                        image=new_image_key,
                        is_active=payload.is_active,
                    )
                    db.add(record)
                else:
                    record.title = payload.title
                    record.link = payload.link
                    record.is_active = payload.is_active
                    if new_image_key:
                        record.image = new_image_key

                await commit(db, "Could not save promo popup.")
                if upload is not None and old_image_key and old_image_key != new_image_key:
                    await storage.delete(old_image_key)
                response_cache.invalidate_prefix("promo:")
                return redirect(request, "admin_promo_popups", "Promo popup saved.")
            except HTTPException as exc:
                if exc.status_code not in {400, 409, 413, 422}:
                    raise
                errors, status = {"form": exc.detail}, exc.status_code
    finally:
        if isinstance(image_file, UploadFile):
            await image_file.close()

    if record_id is not None:
        record = await find_or_404(db, PromoPopup, record_id)
    return await _form_page(request, values, record, errors, status)


@router.get("", name="admin_promo_popups", dependencies=_guard("read"))
async def index(
    request: Request,
    db: AdminDB,
    storage: Storage,
    q: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1),
):
    rows, total_pages, count = await list_page(
        db,
        PromoPopup,
        (PromoPopup.title, PromoPopup.link),
        q,
        page,
        statement=select(PromoPopup).order_by(PromoPopup.is_active.desc(), PromoPopup.id.desc()),
    )
    return render(
        request,
        "promo_popups.html",
        rows=rows,
        count=count,
        q=q,
        page=page,
        total_pages=total_pages,
        image_urls={row.id: storage.url(row.image) for row in rows},
        title="Promo Popups",
        active_page="promo_popups",
    )


@router.get("/new", name="admin_promo_popups_create", dependencies=_guard("create"))
async def create_page(request: Request):
    return await _form_page(request, {"is_active": True})


@router.post("/new", name="admin_promo_popups_create_submit", dependencies=_guard("create"))
async def create_submit(request: Request, db: AdminDB, storage: Storage):
    return await _submit(request, db, storage)


@router.get("/{record_id}/edit", name="admin_promo_popups_edit", dependencies=_guard("update"))
async def edit_page(request: Request, db: AdminDB, record_id: int):
    record = await find_or_404(db, PromoPopup, record_id)
    return await _form_page(
        request,
        {
            "title": record.title,
            "link": record.link or "",
            "is_active": record.is_active,
        },
        record,
    )


@router.post("/{record_id}/edit", name="admin_promo_popups_edit_submit", dependencies=_guard("update"))
async def edit_submit(request: Request, db: AdminDB, storage: Storage, record_id: int):
    record = await find_or_404(db, PromoPopup, record_id)
    return await _submit(request, db, storage, record)


@router.post("/{record_id}/toggle", name="admin_promo_popups_toggle", dependencies=_guard("update"))
async def toggle_active(request: Request, db: AdminDB, record_id: int):
    record = await find_or_404(db, PromoPopup, record_id)
    record.is_active = not record.is_active
    await commit(db, "Could not update promo popup status.")
    response_cache.invalidate_prefix("promo:")
    return redirect(
        request,
        "admin_promo_popups",
        f"Promo popup {'activated' if record.is_active else 'paused'}.",
    )


@router.post("/{record_id}/delete", name="admin_promo_popups_delete", dependencies=_guard("delete"))
async def delete_record(request: Request, db: AdminDB, storage: Storage, record_id: int):
    record = await find_or_404(db, PromoPopup, record_id)
    image_key = record.image
    await db.delete(record)
    await commit(db, "Could not delete promo popup.")
    if image_key:
        await storage.delete(image_key)
    response_cache.invalidate_prefix("promo:")
    return redirect(request, "admin_promo_popups", "Promo popup deleted.")
