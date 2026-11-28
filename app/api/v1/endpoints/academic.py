from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from app.api.dependencies import ApiStorage, DBSession
from app.core.responses import response
from app.core.security import auth_rate_limiter
from app.schemas.response import ApiResponse
from app.schemas.setup import (
    InstitutionListData,
    InstitutionRead,
    InstitutionSuggestInput,
    StudyLevelListData,
)
from app.services.institutions import (
    list_institutions,
    list_study_levels,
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
async def get_study_levels(db: DBSession) -> JSONResponse:
    """Return all active study levels sorted for signup, profile, and filters."""
    data = await list_study_levels(db)
    return response(True, "Study levels retrieved", 200, data)


@router.get("/institutions", response_model=ApiResponse[InstitutionListData])
async def get_institutions(
    db: DBSession,
    storage: ApiStorage,
    study_level: str | None = Query(default=None, max_length=30),
    search: str | None = Query(default=None, max_length=100),
    popular_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> JSONResponse:
    """Return active, verified institutions filtered by study level and search query."""
    data = await list_institutions(
        db,
        storage,
        study_level=study_level,
        search=search,
        popular_only=popular_only,
        limit=limit,
        offset=offset,
    )
    return response(True, "Institutions retrieved", 200, data)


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
