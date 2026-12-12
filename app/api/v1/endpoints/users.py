from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse

from app.api.auth import CurrentStudent, OptionalStudent
from app.api.dependencies import ApiStorage, DBSession, EmailService
from app.core.responses import response
from app.schemas.response import ApiResponse
from app.schemas.users import (
    PayoutUpdateInput,
    ProfileMediaRead,
    StoreSetupInput,
    StoreVisibilityInput,
    StudentProfileDetailRead,
    StudentProfileUpdateInput,
    UsernameCheckRead,
)
from app.services.users import (
    build_profile_detail,
    check_username_availability,
    setup_student_store,
    submit_profile_for_approval,
    update_store_visibility,
    update_student_payout,
    update_student_profile,
    upload_profile_image,
)

router = APIRouter(
    responses={
        401: {"model": ApiResponse[None], "description": "Invalid or missing API/access token"},
        409: {"model": ApiResponse[None], "description": "Username or store handle conflict"},
        413: {"model": ApiResponse[None], "description": "Uploaded file too large"},
        422: {"model": ApiResponse[dict], "description": "Request validation failed"},
    }
)


@router.get("/me/profile", response_model=ApiResponse[StudentProfileDetailRead])
async def get_my_profile(user: CurrentStudent, storage: ApiStorage) -> JSONResponse:
    """Return full student profile, academic info, store/payout settings, and completion score."""
    data = build_profile_detail(user, storage)
    return response(
        True, "Profile retrieved", 200, data, headers={"Cache-Control": "no-store"}
    )


@router.patch("/me/profile", response_model=ApiResponse[StudentProfileDetailRead])
async def patch_my_profile(
    payload: StudentProfileUpdateInput,
    background_tasks: BackgroundTasks,
    user: CurrentStudent,
    db: DBSession,
    email_sender: EmailService,
    storage: ApiStorage,
) -> JSONResponse:
    """Update student academic and personal profile details."""
    data = await update_student_profile(
        db,
        user,
        payload,
        storage,
        email_sender=email_sender,
        background_tasks=background_tasks,
    )
    return response(
        True, "Profile updated", 200, data, headers={"Cache-Control": "no-store"}
    )


@router.post("/me/avatar", response_model=ApiResponse[ProfileMediaRead])
async def upload_my_avatar(
    background_tasks: BackgroundTasks,
    user: CurrentStudent,
    db: DBSession,
    email_sender: EmailService,
    storage: ApiStorage,
    avatar: UploadFile | None = File(default=None),
    file: UploadFile | None = File(default=None),
) -> JSONResponse:
    """Upload profile photo / avatar (multipart) and save its storage key and URL."""
    upload = avatar or file
    if upload is None or not upload.filename:
        raise HTTPException(422, "Choose an image file using the avatar or file field.")
    try:
        data = await upload_profile_image(
            db,
            user,
            upload,
            storage,
            kind="avatar",
            email_sender=email_sender,
            background_tasks=background_tasks,
        )
    finally:
        await upload.close()
    return response(True, "Profile avatar uploaded", 200, data)


@router.post("/me/store-banner", response_model=ApiResponse[ProfileMediaRead])
async def upload_my_store_banner(
    background_tasks: BackgroundTasks,
    user: CurrentStudent,
    db: DBSession,
    email_sender: EmailService,
    storage: ApiStorage,
    banner: UploadFile | None = File(default=None),
    file: UploadFile | None = File(default=None),
) -> JSONResponse:
    """Upload store background/banner image (multipart) and save its storage key and URL."""
    upload = banner or file
    if upload is None or not upload.filename:
        raise HTTPException(422, "Choose an image file using the banner or file field.")
    try:
        data = await upload_profile_image(
            db,
            user,
            upload,
            storage,
            kind="store_banner",
            email_sender=email_sender,
            background_tasks=background_tasks,
        )
    finally:
        await upload.close()
    return response(True, "Store banner uploaded", 200, data)


@router.put("/me/payout", response_model=ApiResponse[StudentProfileDetailRead])
async def put_my_payout(
    payload: PayoutUpdateInput,
    background_tasks: BackgroundTasks,
    user: CurrentStudent,
    db: DBSession,
    email_sender: EmailService,
    storage: ApiStorage,
) -> JSONResponse:
    """Save or update receiving payment account (bKash, Nagad, or Bank Account)."""
    data = await update_student_payout(
        db,
        user,
        payload,
        storage,
        email_sender=email_sender,
        background_tasks=background_tasks,
    )
    return response(
        True, "Payout account updated", 200, data, headers={"Cache-Control": "no-store"}
    )


@router.post("/me/store", response_model=ApiResponse[StudentProfileDetailRead])
async def setup_my_store(
    payload: StoreSetupInput,
    background_tasks: BackgroundTasks,
    user: CurrentStudent,
    db: DBSession,
    email_sender: EmailService,
    storage: ApiStorage,
) -> JSONResponse:
    """Configure or activate the student's store (and optional payout wallet/bank)."""
    data = await setup_student_store(
        db,
        user,
        payload,
        storage,
        email_sender=email_sender,
        background_tasks=background_tasks,
    )
    return response(
        True, "Store details saved", 200, data, headers={"Cache-Control": "no-store"}
    )


@router.patch("/me/store/visibility", response_model=ApiResponse[StudentProfileDetailRead])
async def patch_my_store_visibility(
    payload: StoreVisibilityInput,
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """Publish or unpublish the authenticated student's storefront."""
    data = await update_store_visibility(db, user, payload, storage)
    msg = "Storefront published" if payload.is_store_published else "Storefront unpublished"
    return response(True, msg, 200, data, headers={"Cache-Control": "no-store"})


@router.post("/me/submit-approval", response_model=ApiResponse[StudentProfileDetailRead])
async def submit_my_profile_for_approval(
    background_tasks: BackgroundTasks,
    user: CurrentStudent,
    db: DBSession,
    email_sender: EmailService,
    storage: ApiStorage,
) -> JSONResponse:
    """Verify 100% profile completion and ensure automatic profile approval."""
    data = await submit_profile_for_approval(
        db,
        user,
        storage,
        email_sender=email_sender,
        background_tasks=background_tasks,
    )
    return response(
        True,
        "Profile approved",
        200,
        data,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/check-username", response_model=ApiResponse[UsernameCheckRead])
async def check_username(
    db: DBSession,
    current_student: OptionalStudent,
    username: str = Query(min_length=1, max_length=50),
) -> JSONResponse:
    """Check whether a @username / store handle is valid and available."""
    exclude_id = current_student.id if current_student is not None else None
    data = await check_username_availability(db, username, exclude_user_id=exclude_id)
    return response(True, "Username availability checked", 200, data)
