from fastapi import APIRouter, Depends, Request

from app.admin.templating import render
from app.permissions.dependencies import require_permission

router = APIRouter(prefix="/notes", dependencies=[Depends(require_permission("notes:read"))])


@router.get("", name="admin_notes")
async def notes(request: Request):
    return render(request, "notes.html", title="Notes", active_page="notes")
