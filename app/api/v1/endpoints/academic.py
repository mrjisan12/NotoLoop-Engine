from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.api.auth import OptionalStudent, OptionalStudentStrict
from app.api.dependencies import ApiStorage, DBSession
from app.core.cache import build_cache_key, cached_json_response
from app.core.responses import response
from app.core.security import auth_rate_limiter
from app.models import ContactRequest, PromoPopup, Suggestion
from app.schemas.contact import ContactCreateInput, ContactRead
from app.schemas.promo import PromoPopupRead
from app.schemas.response import ApiResponse
from app.schemas.suggestion import SuggestionCreateInput, SuggestionRead
from app.schemas.setup import (
    DocumentTypeListData,
    InstitutionListData,
    InstitutionRead,
    InstitutionSuggestInput,
    StudyLevelListData,
    SubjectListData,
)
from app.services.institutions import (
    list_document_types,
    list_institutions,
    list_study_levels,
    list_subjects,
    resolve_institution,
    serialize_institution,
    suggest_institution,
)

router = APIRouter(
    responses={
        401: {"model": ApiResponse[None], "description": "Invalid or missing API token"},
        404: {"model": ApiResponse[None], "description": "Resource not found"},
        422: {"model": ApiResponse[dict], "description": "Request validation failed"},
    }
)


@router.get("/study-levels", response_model=ApiResponse[StudyLevelListData])
async def get_study_levels(request: Request, db: DBSession) -> Response:
    """Return all active study levels sorted for signup, profile, and filters."""
    return await cached_json_response(
        request,
        "academic:study-levels",
        "Study levels retrieved",
        lambda: list_study_levels(db),
        ttl_seconds=60,
        max_age=0,
        stale_while_revalidate=10,
    )


@router.get("/document-types", response_model=ApiResponse[DocumentTypeListData])
async def get_document_types(request: Request, db: DBSession) -> Response:
    """Return the fixed list of active admin-configured document types for note uploads and filters."""
    return await cached_json_response(
        request,
        "academic:document-types",
        "Document types retrieved",
        lambda: list_document_types(db),
        ttl_seconds=60,
        max_age=0,
        stale_while_revalidate=10,
    )


@router.get("/promo-popup", response_model=ApiResponse[PromoPopupRead | None])
async def get_active_promo_popup(
    request: Request, db: DBSession, storage: ApiStorage
) -> Response:
    """Return the latest active promotional popup banner for the landing page."""

    async def _load() -> PromoPopupRead | None:
        row = await db.scalar(
            select(PromoPopup)
            .where(PromoPopup.is_active.is_(True))
            .order_by(PromoPopup.updated_at.desc(), PromoPopup.id.desc())
            .limit(1)
        )
        if row is None:
            return None
        image_url = storage.url(row.image)
        if not image_url:
            return None
        return PromoPopupRead(
            id=row.id,
            title=row.title,
            link=row.link,
            image_url=image_url,
            is_active=row.is_active,
            updated_at=row.updated_at,
        )

    return await cached_json_response(
        request,
        "promo:active",
        "Active promo popup retrieved",
        _load,
        ttl_seconds=60,
        max_age=0,
        stale_while_revalidate=10,
    )


@router.get("/subjects", response_model=ApiResponse[SubjectListData])
async def get_subjects(request: Request, db: DBSession) -> Response:
    """Return active admin-configured subjects for note uploads and catalog filters."""
    return await cached_json_response(
        request,
        "academic:subjects",
        "Subjects retrieved",
        lambda: list_subjects(db),
        ttl_seconds=60,
        max_age=0,
        stale_while_revalidate=10,
    )


@router.get("/institutions", response_model=ApiResponse[InstitutionListData])
async def get_institutions(
    request: Request,
    db: DBSession,
    storage: ApiStorage,
    study_level: str | None = Query(default=None, max_length=30),
    search: str | None = Query(default=None, max_length=100),
    popular_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> Response:
    """Return active, verified institutions filtered by study level and search query."""
    cache_key = build_cache_key(
        "academic:institutions",
        study_level=study_level or "",
        search=(search or "").strip().lower(),
        popular_only=popular_only,
        limit=limit,
        offset=offset,
    )
    return await cached_json_response(
        request,
        cache_key,
        "Institutions retrieved",
        lambda: list_institutions(
            db,
            storage,
            study_level=study_level,
            search=search,
            popular_only=popular_only,
            limit=limit,
            offset=offset,
        ),
        ttl_seconds=60,
        max_age=0,
        stale_while_revalidate=10,
    )


@router.get("/institutions/{institution_id}", response_model=ApiResponse[InstitutionRead])
async def get_institution_detail(
    institution_id: str, db: DBSession, storage: ApiStorage
) -> JSONResponse:
    """Get a single active, verified institution by numeric ID or slug."""
    inst = await resolve_institution(db, institution_id, public_only=True)
    return response(True, "Institution retrieved", 200, serialize_institution(inst, storage))


@router.post(
    "/institutions/suggest",
    response_model=ApiResponse[InstitutionRead],
    status_code=201,
    responses={
        409: {"model": ApiResponse[None], "description": "Institution already exists"},
        429: {"model": ApiResponse[None], "description": "Too many suggestion requests"},
    },
)
async def suggest_custom_institution(
    payload: InstitutionSuggestInput,
    request: Request,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """Submit a custom institution during signup with is_verified=false for admin review."""
    auth_rate_limiter.check(request, "institution-suggest")
    data, created = await suggest_institution(db, payload, storage)
    if created:
        return response(True, "Institution submitted for admin review", 201, data)
    return response(True, "Pending institution matched for admin review", 200, data)


@router.post(
    "/suggestions",
    response_model=ApiResponse[SuggestionRead],
    status_code=201,
    responses={
        429: {"model": ApiResponse[None], "description": "Too many suggestion requests"},
    },
)
async def submit_suggestion(
    payload: SuggestionCreateInput,
    request: Request,
    db: DBSession,
    user: OptionalStudentStrict,
) -> JSONResponse:
    """Submit a suggestion from the frontend suggestion box (captures user info if signed in, NULL if guest)."""
    auth_rate_limiter.check(request, "suggestions")
    row = Suggestion(
        user_id=user.id if user is not None else None,
        user_name=user.full_name if user is not None else None,
        user_email=user.email if user is not None else None,
        rating=payload.rating,
        description=payload.description,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return response(
        True,
        "Thank you for your suggestion!",
        201,
        SuggestionRead(
            id=row.id,
            user_id=row.user_id,
            user_name=row.user_name,
            user_email=row.user_email,
            rating=row.rating,
            description=row.description,
            created_at=row.created_at,
        ),
    )


@router.post(
    "/contact",
    response_model=ApiResponse[ContactRead],
    status_code=201,
    responses={
        429: {"model": ApiResponse[None], "description": "Too many contact requests"},
    },
)
async def submit_contact_request(
    payload: ContactCreateInput,
    request: Request,
    db: DBSession,
    user: OptionalStudentStrict,
) -> JSONResponse:
    """Submit a Contact Us inquiry and store it for admin review."""
    auth_rate_limiter.check(request, "contact-us")
    row = ContactRequest(
        user_id=user.id if user is not None else None,
        name=payload.name,
        email=str(payload.email),
        query=payload.query,
        is_read=False,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return response(
        True,
        "Your message has been sent! We will get back to you soon.",
        201,
        ContactRead(
            id=row.id,
            name=row.name,
            email=row.email,
            query=row.query,
            is_read=row.is_read,
            created_at=row.created_at,
        ),
    )
