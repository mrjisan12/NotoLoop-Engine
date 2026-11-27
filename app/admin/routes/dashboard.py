from fastapi import APIRouter, Request

from app.admin.dependencies import AdminDB, CurrentAdmin
from app.admin.services.dashboard import dashboard_data
from app.admin.templating import render

router = APIRouter()


@router.get("/", name="admin_dashboard")
async def dashboard(request: Request, actor: CurrentAdmin, db: AdminDB):
    return render(
        request,
        "dashboard.html",
        title="Overview",
        active_page="dashboard",
        **await dashboard_data(db, actor),
    )
