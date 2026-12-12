from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from app.api.auth import require_api_permission
from app.api.dependencies import ApiStorage, DBSession
from app.core.responses import response
from app.models import User
from app.schemas.my_resources import (
    ModerationDecisionInput,
    ModerationDecisionRead,
    ModerationQueueListData,
)
from app.schemas.response import ApiResponse
from app.services.my_resources import (
    decide_resource_moderation,
    list_moderation_queue,
)

router = APIRouter(
    responses={
        401: {"model": ApiResponse[None], "description": "Invalid or missing API/admin access token"},
        403: {"model": ApiResponse[None], "description": "Missing required admin permission"},
        404: {"model": ApiResponse[None], "description": "Resource not found"},
        422: {"model": ApiResponse[dict], "description": "Request validation failed"},
    }
)


@router.get("/moderation/queue", response_model=ApiResponse[ModerationQueueListData])
async def get_moderation_queue(
    db: DBSession,
    storage: ApiStorage,
    actor: User = Depends(require_api_permission("moderation:read")),
    status: str = Query(default="in_review", max_length=30),
    search: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=50),
) -> JSONResponse:
    """List submitted notes waiting in the admin moderation queue (defaults to in_review)."""
    data = await list_moderation_queue(
        db, actor, storage, status=status, search=search, page=page, limit=limit
    )
    return response(True, "Moderation queue retrieved", 200, data)


@router.post(
    "/moderation/{resource_id}/decision",
    response_model=ApiResponse[ModerationDecisionRead],
    responses={400: {"model": ApiResponse[None], "description": "Resource cannot be moderated"}},
)
async def submit_moderation_decision(
    resource_id: int,
    payload: ModerationDecisionInput,
    db: DBSession,
    actor: User = Depends(require_api_permission("moderation:update")),
) -> JSONResponse:
    """Approve (Published or Unlisted) or reject a submitted resource with a required reason."""
    data = await decide_resource_moderation(db, actor, resource_id, payload)
    return response(True, "Moderation decision recorded", 200, data)
