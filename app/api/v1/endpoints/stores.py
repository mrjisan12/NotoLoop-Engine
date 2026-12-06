from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.api.auth import CurrentStudent, OptionalStudent
from app.api.dependencies import ApiStorage, DBSession, EmailService
from app.core.responses import response
from app.schemas.response import ApiResponse
from app.schemas.stores import (
    PopularStoresListData,
    StoreFollowStateRead,
    StoreMessageCreateInput,
    StoreMessageRead,
    StoreProfilePublicRead,
    StoreResourceListData,
    StoreReviewListData,
)
from app.services.stores import (
    follow_store,
    get_public_store_profile,
    list_popular_stores,
    list_store_resources,
    list_store_reviews,
    send_store_message,
    unfollow_store,
)

router = APIRouter(
    responses={
        401: {"model": ApiResponse[None], "description": "Invalid or missing API/access token"},
        404: {"model": ApiResponse[None], "description": "Store not found"},
        422: {"model": ApiResponse[dict], "description": "Request validation failed"},
    }
)


@router.get("/popular", response_model=ApiResponse[PopularStoresListData])
async def get_popular_stores(
    db: DBSession,
    storage: ApiStorage,
    study_level: str | None = Query(default=None, max_length=30),
    institution: str | None = Query(default=None, max_length=120),
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=12, ge=1, le=50),
) -> JSONResponse:
    """List top-rated verified public student stores for landing page sliders."""
    data = await list_popular_stores(
        db,
        storage,
        study_level=study_level,
        institution=institution,
        search=search,
        limit=limit,
    )
    return response(True, "Popular stores retrieved", 200, data)


@router.get("/{username}", response_model=ApiResponse[StoreProfilePublicRead])
async def get_store_profile(
    username: str,
    db: DBSession,
    storage: ApiStorage,
    viewer: OptionalStudent,
) -> JSONResponse:
    """Return a public store profile, stats, ratings, and follower count."""
    data = await get_public_store_profile(db, username, storage, viewer=viewer)
    return response(True, "Store profile retrieved", 200, data)


@router.get("/{username}/resources", response_model=ApiResponse[StoreResourceListData])
async def get_store_resources(
    username: str,
    db: DBSession,
    storage: ApiStorage,
    doc_type: str | None = Query(default=None, max_length=40),
    search: str | None = Query(default=None, max_length=100),
    sort: str = Query(default="newest", pattern="^(newest|popular|price_asc|price_desc|rating)$"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=12, ge=1, le=50),
) -> JSONResponse:
    """List a store's published resources filtered by doc_type (Notes, Question Banks, Guides)."""
    data = await list_store_resources(
        db,
        username,
        storage,
        doc_type=doc_type,
        search=search,
        sort=sort,
        page=page,
        limit=limit,
    )
    return response(True, "Store resources retrieved", 200, data)


@router.get("/{username}/reviews", response_model=ApiResponse[StoreReviewListData])
async def get_store_reviews(
    username: str,
    db: DBSession,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=50),
) -> JSONResponse:
    """List paginated verified buyer reviews and rating summary for a public store."""
    data = await list_store_reviews(db, username, page=page, limit=limit)
    return response(True, "Store reviews retrieved", 200, data)


@router.post(
    "/{username}/follow",
    response_model=ApiResponse[StoreFollowStateRead],
    responses={400: {"model": ApiResponse[None], "description": "Cannot follow own store"}},
)
async def follow_student_store(
    username: str,
    user: CurrentStudent,
    db: DBSession,
) -> JSONResponse:
    """Follow an approved public student store."""
    data, created = await follow_store(db, username, user)
    if created:
        return response(True, "Store followed", 201, data)
    return response(True, "Already following store", 200, data)


@router.delete("/{username}/follow", response_model=ApiResponse[StoreFollowStateRead])
async def unfollow_student_store(
    username: str,
    user: CurrentStudent,
    db: DBSession,
) -> JSONResponse:
    """Unfollow a student store."""
    data = await unfollow_store(db, username, user)
    return response(True, "Store unfollowed", 200, data)


@router.post(
    "/{username}/message",
    response_model=ApiResponse[StoreMessageRead],
    status_code=201,
    responses={400: {"model": ApiResponse[None], "description": "Cannot message own store"}},
)
async def message_store_owner(
    username: str,
    payload: StoreMessageCreateInput,
    db: DBSession,
    email_sender: EmailService,
    sender: CurrentStudent,
) -> JSONResponse:
    """Send a direct inquiry message to a public store owner (authenticated students only)."""
    data = await send_store_message(
        db, username, payload, sender=sender, email_sender=email_sender
    )
    return response(True, "Inquiry sent to store owner", 201, data)
