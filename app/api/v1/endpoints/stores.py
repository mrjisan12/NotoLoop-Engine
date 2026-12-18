from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

from app.api.auth import CurrentStudent, OptionalStudent
from app.api.dependencies import ApiStorage, DBSession, EmailService
from app.core.cache import build_cache_key, cached_json_response
from app.core.responses import response
from app.schemas.response import ApiResponse
from app.schemas.stores import (
    AllStoresListData,
    PopularStoresListData,
    StoreFollowStateRead,
    StoreMessageCreateInput,
    StoreMessageRead,
    StoreProfilePublicRead,
    StoreResourceListData,
    StoreReviewCreateInput,
    StoreReviewListData,
    StoreReviewMutationResponseRead,
    StoreReviewsSummaryRead,
    StoreReviewUpdateInput,
)
from app.services.stores import (
    create_store_review,
    delete_store_review,
    follow_store,
    get_public_store_profile,
    list_all_stores,
    list_popular_stores,
    list_store_resources,
    list_store_reviews,
    unfollow_store,
    update_store_review,
)

router = APIRouter(
    responses={
        401: {"model": ApiResponse[None], "description": "Invalid or missing API/access token"},
        404: {"model": ApiResponse[None], "description": "Store not found"},
        422: {"model": ApiResponse[dict], "description": "Request validation failed"},
    }
)


@router.get("", response_model=ApiResponse[AllStoresListData])
async def get_all_stores(
    request: Request,
    db: DBSession,
    storage: ApiStorage,
    study_level: str | None = Query(default=None, max_length=30),
    institution: str | None = Query(default=None, max_length=120),
    search: str | None = Query(default=None, max_length=100),
    sort: str = Query(default="popular", pattern="^(popular|rating|sales|newest)$"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=12, ge=1, le=50),
) -> Response:
    """List and search all verified public student stores with pagination."""
    cache_key = build_cache_key(
        "stores:popular",
        mode="catalog",
        study_level=study_level or "",
        institution=(institution or "").strip().lower(),
        search=(search or "").strip().lower(),
        sort=sort,
        page=page,
        limit=limit,
    )
    return await cached_json_response(
        request,
        cache_key,
        "Stores retrieved",
        lambda: list_all_stores(
            db,
            storage,
            study_level=study_level,
            institution=institution,
            search=search,
            sort=sort,
            page=page,
            limit=limit,
        ),
        ttl_seconds=60,
        max_age=60,
        stale_while_revalidate=120,
    )


@router.get("/popular", response_model=ApiResponse[PopularStoresListData])
async def get_popular_stores(
    request: Request,
    db: DBSession,
    storage: ApiStorage,
    study_level: str | None = Query(default=None, max_length=30),
    institution: str | None = Query(default=None, max_length=120),
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=12, ge=1, le=50),
) -> Response:
    """List top-rated verified public student stores for landing page sliders."""
    cache_key = build_cache_key(
        "stores:popular",
        study_level=study_level or "",
        institution=(institution or "").strip().lower(),
        search=(search or "").strip().lower(),
        limit=limit,
    )
    return await cached_json_response(
        request,
        cache_key,
        "Popular stores retrieved",
        lambda: list_popular_stores(
            db,
            storage,
            study_level=study_level,
            institution=institution,
            search=search,
            limit=limit,
        ),
        ttl_seconds=60,
        max_age=60,
        stale_while_revalidate=120,
    )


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
    storage: ApiStorage,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=50),
) -> JSONResponse:
    """List paginated verified buyer reviews and rating summary for a public store."""
    data = await list_store_reviews(db, username, page=page, limit=limit, storage=storage)
    return response(True, "Store reviews retrieved", 200, data)


@router.post(
    "/{username}/reviews",
    response_model=ApiResponse[StoreReviewMutationResponseRead],
    status_code=201,
)
async def submit_store_review(
    username: str,
    payload: StoreReviewCreateInput,
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """Submit a store-level review/compliment (authenticated users, cannot review own store)."""
    data = await create_store_review(db, username, payload, reviewer=user, storage=storage)
    return response(True, "Store review submitted", 201, data)


@router.patch(
    "/{username}/reviews/{review_id}",
    response_model=ApiResponse[StoreReviewMutationResponseRead],
)
async def edit_store_review(
    username: str,
    review_id: int,
    payload: StoreReviewUpdateInput,
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """Edit the authenticated user's own store review."""
    data = await update_store_review(
        db, username, review_id, payload, reviewer=user, storage=storage
    )
    return response(True, "Store review updated", 200, data)


@router.delete(
    "/{username}/reviews/{review_id}",
    response_model=ApiResponse[StoreReviewsSummaryRead],
)
async def remove_store_review(
    username: str,
    review_id: int,
    user: CurrentStudent,
    db: DBSession,
) -> JSONResponse:
    """Delete the authenticated user's own store review."""
    data = await delete_store_review(db, username, review_id, reviewer=user)
    return response(True, "Store review deleted", 200, data)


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
    responses={410: {"model": ApiResponse[None], "description": "Store messaging disabled"}},
)
async def message_store_owner(
    username: str,
    payload: StoreMessageCreateInput,
    db: DBSession,
    email_sender: EmailService,
    sender: CurrentStudent,
) -> JSONResponse:
    """Store internal messaging is disabled per platform policy."""
    raise HTTPException(410, "Store internal messaging is disabled.")
