from __future__ import annotations

from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from app.api.auth import CurrentStudent
from app.api.dependencies import ApiStorage, DBSession
from app.core.cache import build_cache_key, cached_json_response
from app.core.responses import response
from app.schemas.blog import BlogListData, BlogPostDetailRead, BlogPostRead
from app.schemas.response import ApiResponse
from app.services.blog import (
    create_my_blog,
    delete_my_blog,
    get_public_blog_by_slug,
    list_my_blogs,
    list_public_blogs,
    update_my_blog,
)

public_router = APIRouter(
    responses={
        401: {"model": ApiResponse[None], "description": "Invalid or missing API token"},
        404: {"model": ApiResponse[None], "description": "Blog article not found"},
    }
)

my_router = APIRouter(
    responses={
        401: {"model": ApiResponse[None], "description": "Invalid or missing API/access token"},
        403: {"model": ApiResponse[None], "description": "Forbidden"},
        404: {"model": ApiResponse[None], "description": "Blog article not found"},
        422: {"model": ApiResponse[dict], "description": "Request validation failed"},
    }
)


@public_router.get("", response_model=ApiResponse[BlogListData])
async def get_blogs(
    request: Request,
    db: DBSession,
    storage: ApiStorage,
    search: str | None = Query(default=None, max_length=100),
    category: str | None = Query(default=None, max_length=80),
    tag: str | None = Query(default=None, max_length=40),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=12, ge=1, le=50),
) -> Response:
    """List published academic blog articles."""
    cache_key = build_cache_key(
        "blogs:list",
        search=search or "",
        category=category or "",
        tag=tag or "",
        page=page,
        limit=limit,
    )
    return await cached_json_response(
        request,
        cache_key,
        "Blog articles retrieved",
        lambda: list_public_blogs(
            db,
            storage,
            search=search,
            category=category,
            tag=tag,
            page=page,
            limit=limit,
        ),
        ttl_seconds=60,
        max_age=0,
        stale_while_revalidate=10,
    )


@public_router.get("/{slug}", response_model=ApiResponse[BlogPostDetailRead])
async def get_blog_detail(
    slug: str,
    request: Request,
    db: DBSession,
    storage: ApiStorage,
) -> Response:
    """Fetch a single published blog article by slug."""
    cache_key = build_cache_key("blogs:detail", slug=slug)
    return await cached_json_response(
        request,
        cache_key,
        "Blog article retrieved",
        lambda: get_public_blog_by_slug(db, slug, storage),
        ttl_seconds=60,
        max_age=0,
        stale_while_revalidate=10,
    )


@my_router.get("", response_model=ApiResponse[list[BlogPostRead]])
async def get_my_blogs(
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """List all blog articles (published & drafts) authored by the authenticated student."""
    items = await list_my_blogs(db, user, storage)
    return response(
        True,
        "My blog articles retrieved",
        200,
        items,
        headers={"Cache-Control": "no-store"},
    )


@my_router.post("", response_model=ApiResponse[BlogPostRead], status_code=201)
async def post_my_blog(
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
    title: str = Form(..., min_length=4, max_length=220),
    content: str = Form(..., min_length=20),
    excerpt: str = Form(default="", max_length=500),
    category: str = Form(default="Study Tips", max_length=80),
    tags: str = Form(default=""),
    is_published: bool = Form(default=True),
    cover_image: UploadFile | None = File(default=None),
) -> JSONResponse:
    """Create and publish (or save as draft) a student blog article."""
    try:
        data = await create_my_blog(
            db,
            user,
            title=title,
            excerpt=excerpt,
            content=content,
            category=category,
            tags_raw=tags,
            is_published=is_published,
            cover_image=cover_image,
            storage=storage,
        )
    finally:
        if cover_image is not None:
            await cover_image.close()

    return response(
        True,
        "Blog article published" if data.is_published else "Blog draft saved",
        201,
        data,
        headers={"Cache-Control": "no-store"},
    )


@my_router.patch("/{blog_id}", response_model=ApiResponse[BlogPostRead])
async def edit_my_blog(
    blog_id: int,
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
    title: str | None = Form(default=None),
    content: str | None = Form(default=None),
    excerpt: str | None = Form(default=None),
    category: str | None = Form(default=None),
    tags: str | None = Form(default=None),
    is_published: bool | None = Form(default=None),
    cover_image: UploadFile | None = File(default=None),
) -> JSONResponse:
    """Update an existing blog article owned by the authenticated student."""
    try:
        data = await update_my_blog(
            db,
            user,
            blog_id,
            title=title,
            excerpt=excerpt,
            content=content,
            category=category,
            tags_raw=tags,
            is_published=is_published,
            cover_image=cover_image,
            storage=storage,
        )
    finally:
        if cover_image is not None:
            await cover_image.close()

    return response(
        True,
        "Blog article updated",
        200,
        data,
        headers={"Cache-Control": "no-store"},
    )


@my_router.delete("/{blog_id}", response_model=ApiResponse[None])
async def remove_my_blog(
    blog_id: int,
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """Delete a blog article owned by the authenticated student."""
    await delete_my_blog(db, user, blog_id, storage)
    return response(
        True,
        "Blog article deleted",
        200,
        None,
        headers={"Cache-Control": "no-store"},
    )
