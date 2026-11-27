from fastapi import APIRouter, Depends, Request

from app.admin.dependencies import AdminDB
from app.admin.services.dashboard import analytics_data
from app.admin.templating import render
from app.permissions.dependencies import require_permission

router = APIRouter(
    prefix="/analytics", dependencies=[Depends(require_permission("analytics:read"))]
)


@router.get("", name="admin_analytics")
async def analytics(request: Request, db: AdminDB):
    return render(
        request,
        "analytics.html",
        title="Analytics",
        active_page="analytics",
        **await analytics_data(db),
    )
