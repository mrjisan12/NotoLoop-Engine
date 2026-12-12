from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.api.auth import CurrentStudent
from app.api.dependencies import ApiStorage, DBSession
from app.core.responses import response
from app.schemas.my_resources import (
    MyResourceCreateInput,
    MyResourceDeleteRead,
    MyResourceDownloadRead,
    MyResourceListData,
    MyResourceRead,
    MyResourceUpdateInput,
)
from app.schemas.response import ApiResponse
from app.services.my_resources import (
    create_my_resource,
    delete_my_resource,
    generate_my_resource_download,
    list_my_resources,
    update_my_resource,
)

router = APIRouter(
    responses={
        401: {"model": ApiResponse[None], "description": "Invalid or missing API/access token"},
        403: {"model": ApiResponse[None], "description": "Resource permission denied"},
        404: {"model": ApiResponse[None], "description": "Resource not found"},
        413: {"model": ApiResponse[None], "description": "Uploaded PDF exceeds size limit"},
        422: {"model": ApiResponse[dict], "description": "Request validation failed"},
    }
)


def _validation_http_error(exc: ValidationError) -> HTTPException:
    errors = [
        {"location": err["loc"], "message": err["msg"], "type": err["type"]}
        for err in exc.errors()
    ]
    return HTTPException(422, {"errors": errors})


@router.get("", response_model=ApiResponse[MyResourceListData])
async def get_my_resources(
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
    status: str | None = Query(default=None, max_length=30),
    search: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=50),
) -> JSONResponse:
    """List the signed-in creator's uploaded notes with status, sales, earnings, and moderation score."""
    data = await list_my_resources(
        db,
        user,
        storage,
        status=status,
        search=search,
        page=page,
        limit=limit,
    )
    return response(True, "Creator resources retrieved", 200, data)


@router.post("", response_model=ApiResponse[MyResourceRead], status_code=201)
async def upload_my_resource(
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
    title: Annotated[str, Form()],
    doc_type: Annotated[str, Form()],
    price: Annotated[int, Form()] = 0,
    original_price: Annotated[int | None, Form()] = None,
    course_code: Annotated[str | None, Form()] = None,
    course_name: Annotated[str | None, Form()] = None,
    department: Annotated[str | None, Form()] = None,
    description: Annotated[str | None, Form()] = None,
    university: Annotated[str | None, Form()] = None,
    level: Annotated[str | None, Form()] = None,
    subject: Annotated[str | None, Form()] = None,
    page_count: Annotated[int | None, Form()] = None,
    semester: Annotated[str | None, Form()] = None,
    language: Annotated[str, Form()] = "English",
    whats_included: Annotated[str | None, Form()] = None,
    status: Annotated[str, Form()] = "in_review",
    file: UploadFile | None = File(default=None),
    pdf: UploadFile | None = File(default=None),
) -> JSONResponse:
    """Upload a new PDF study note with metadata (initial status defaults to in_review)."""
    upload = file or pdf
    if upload is None or not upload.filename:
        raise HTTPException(422, "Attach a master PDF file using the 'file' field.")
    try:
        try:
            payload = MyResourceCreateInput(
                title=title,
                doc_type=doc_type,
                price=price,
                original_price=original_price if original_price != "" else None,
                course_code=course_code or None,
                course_name=course_name or None,
                department=department or None,
                description=description or None,
                university=university or None,
                level=level or None,
                subject=subject or None,
                page_count=page_count,
                semester=semester or None,
                language=language or "English",
                whats_included=whats_included or None,
                status=status,
            )
        except ValidationError as exc:
            raise _validation_http_error(exc) from None

        data = await create_my_resource(db, user, payload, upload, storage)
    finally:
        await upload.close()
    return response(True, "Resource uploaded", 201, data)


@router.patch("/{resource_id}", response_model=ApiResponse[MyResourceRead])
async def patch_my_resource(
    resource_id: int,
    request: Request,
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """Update note metadata, toggle Published <-> Unlisted, or replace master PDF (JSON or multipart)."""
    content_type = (request.headers.get("content-type") or "").lower()
    upload = None
    raw_fields: dict = {}

    try:
        if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
            form = await request.form()
            for key, val in form.multi_items():
                if hasattr(val, "filename"):
                    if key in {"file", "pdf"} and val.filename:
                        upload = val
                else:
                    raw_fields[key] = None if val == "" and key in {
                        "original_price",
                        "page_count",
                        "course_code",
                        "course_name",
                        "department",
                        "description",
                        "university",
                        "level",
                        "subject",
                        "semester",
                    } else val
        else:
            try:
                body = await request.json()
            except Exception:
                raise HTTPException(422, "Send valid JSON or multipart/form-data body.") from None
            if not isinstance(body, dict):
                raise HTTPException(422, "Request body must be a JSON object.")
            raw_fields = body

        try:
            payload = MyResourceUpdateInput.model_validate(raw_fields)
        except ValidationError as exc:
            raise _validation_http_error(exc) from None

        data = await update_my_resource(db, user, resource_id, payload, storage, upload=upload)
    finally:
        if upload is not None:
            await upload.close()

    return response(True, "Resource updated", 200, data)


@router.delete("/{resource_id}", response_model=ApiResponse[MyResourceDeleteRead])
async def remove_my_resource(
    resource_id: int,
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """Delete an uploaded note (soft-deletes if already purchased by buyers)."""
    data = await delete_my_resource(db, user, resource_id, storage)
    msg = (
        "Resource soft-deleted to preserve buyer access"
        if data.deletion_mode == "soft_deleted"
        else "Resource deleted"
    )
    return response(True, msg, 200, data)


@router.get("/{resource_id}/download", response_model=ApiResponse[MyResourceDownloadRead])
async def download_my_resource(
    resource_id: int,
    user: CurrentStudent,
    db: DBSession,
) -> JSONResponse:
    """Return a short-lived signed download URL for the creator's own master PDF."""
    data = await generate_my_resource_download(db, user, resource_id)
    return response(True, "Signed download URL generated", 200, data)
