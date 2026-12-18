from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse

from app.api.auth import CurrentStudent, OptionalStudent
from app.api.dependencies import ApiStorage, DBSession
from app.core.cache import build_cache_key, cached_json_response
from app.core.responses import response
from app.schemas.resources import (
    ResourceCatalogListData,
    ResourceDetailRead,
    ResourceFiltersData,
    ResourcePreviewRead,
    ResourceReviewCreateInput,
    ResourceReviewCreateResponseRead,
    ResourceReviewDeleteRead,
    ResourceReviewUpdateInput,
    TrendingResourcesData,
)
from app.schemas.response import ApiResponse
from app.services.resources import (
    create_resource_review,
    delete_resource_review,
    get_resource_detail,
    get_resource_filters_metadata,
    get_resource_preview,
    list_resources,
    list_trending_resources,
    update_resource_review,
)

router = APIRouter(
    responses={
        401: {"model": ApiResponse[None], "description": "Invalid or missing API/access token"},
        404: {"model": ApiResponse[None], "description": "Resource not found"},
        422: {"model": ApiResponse[dict], "description": "Request validation failed"},
    }
)


@router.get("", response_model=ApiResponse[ResourceCatalogListData])
async def get_resources_catalog(
    request: Request,
    db: DBSession,
    storage: ApiStorage,
    search: str | None = Query(default=None, max_length=120),
    store: list[str] | None = Query(default=None),
    university: list[str] | None = Query(default=None),
    level: list[str] | None = Query(default=None),
    subject: list[str] | None = Query(default=None),
    doc_type: list[str] | None = Query(default=None),
    max_price: int | None = Query(default=None, ge=0),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    sort: str = Query(
        default="popular",
        pattern="^(popular|newest|rating|price[-_]asc|price[-_]desc)$",
    ),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=12, ge=1, le=50),
) -> Response:
    """Search and filter the public marketplace catalog."""
    cache_key = build_cache_key(
        "resources:catalog",
        search=(search or "").strip().lower(),
        store=",".join(sorted(store or [])),
        university=",".join(sorted(university or [])),
        level=",".join(sorted(level or [])),
        subject=",".join(sorted(subject or [])),
        doc_type=",".join(sorted(doc_type or [])),
        max_price=max_price if max_price is not None else "",
        min_rating=min_rating if min_rating is not None else "",
        sort=sort,
        page=page,
        limit=limit,
    )
    return await cached_json_response(
        request,
        cache_key,
        "Resources retrieved",
        lambda: list_resources(
            db,
            storage,
            search=search,
            store=store,
            university=university,
            level=level,
            subject=subject,
            doc_type=doc_type,
            max_price=max_price,
            min_rating=min_rating,
            sort=sort,
            page=page,
            limit=limit,
        ),
        ttl_seconds=45,
        max_age=45,
        stale_while_revalidate=90,
    )


@router.get("/trending", response_model=ApiResponse[TrendingResourcesData])
async def get_trending_resources(
    request: Request,
    db: DBSession,
    storage: ApiStorage,
    limit: int = Query(default=8, ge=1, le=24),
    featured_only: bool = Query(default=False),
) -> Response:
    """List trending and featured resources for the landing page."""
    cache_key = build_cache_key(
        "resources:trending",
        limit=limit,
        featured_only=featured_only,
    )
    return await cached_json_response(
        request,
        cache_key,
        "Trending resources retrieved",
        lambda: list_trending_resources(
            db, storage, limit=limit, featured_only=featured_only
        ),
        ttl_seconds=60,
        max_age=60,
        stale_while_revalidate=120,
    )


@router.get("/filters", response_model=ApiResponse[ResourceFiltersData])
async def get_resources_filters(request: Request, db: DBSession) -> Response:
    """Return catalog facet counts for universities, study levels, subjects, and doc types."""
    return await cached_json_response(
        request,
        "resources:filters",
        "Resource filters retrieved",
        lambda: get_resource_filters_metadata(db),
        ttl_seconds=120,
        max_age=120,
        stale_while_revalidate=240,
    )


@router.get("/{slug}", response_model=ApiResponse[ResourceDetailRead])
async def get_resource_by_slug(
    slug: str,
    db: DBSession,
    storage: ApiStorage,
    viewer: OptionalStudent,
) -> JSONResponse:
    """Return full resource details, seller summary, whats_included, reviews, and related notes."""
    data = await get_resource_detail(db, slug, storage, viewer=viewer)
    return response(True, "Resource retrieved", 200, data)


@router.get("/{slug}/preview", response_model=ApiResponse[ResourcePreviewRead])
async def get_resource_preview_pages(
    slug: str,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """Return watermarked sample preview page URLs for a public resource."""
    data = await get_resource_preview(db, slug, storage)
    return response(True, "Resource preview retrieved", 200, data)


@router.post(
    "/{slug}/reviews",
    response_model=ApiResponse[ResourceReviewCreateResponseRead],
    status_code=201,
    responses={
        400: {"model": ApiResponse[None], "description": "Seller cannot review own resource"},
        403: {"model": ApiResponse[None], "description": "Only verified buyers can review"},
        409: {"model": ApiResponse[None], "description": "Duplicate review for this resource"},
    },
)
async def submit_resource_review(
    slug: str,
    payload: ResourceReviewCreateInput,
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """Submit a rating and review for a purchased resource (verified buyers only)."""
    data = await create_resource_review(db, slug, payload, buyer=user, storage=storage)
    return response(True, "Review submitted", 201, data)


@router.patch(
    "/{slug}/reviews/{review_id}",
    response_model=ApiResponse[ResourceReviewCreateResponseRead],
)
async def edit_resource_review(
    slug: str,
    review_id: int,
    payload: ResourceReviewUpdateInput,
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """Update the authenticated user's own note review."""
    data = await update_resource_review(
        db, slug, review_id, payload, reviewer=user, storage=storage
    )
    return response(True, "Review updated", 200, data)


@router.delete(
    "/{slug}/reviews/{review_id}",
    response_model=ApiResponse[ResourceReviewDeleteRead],
)
async def remove_resource_review(
    slug: str,
    review_id: int,
    user: CurrentStudent,
    db: DBSession,
) -> JSONResponse:
    """Delete the authenticated user's own note review."""
    data = await delete_resource_review(db, slug, review_id, reviewer=user)
    return response(True, "Review deleted", 200, data)
