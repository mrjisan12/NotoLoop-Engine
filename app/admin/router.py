from fastapi import APIRouter, Depends

from app.admin.dependencies import verify_csrf
from app.admin.routes import analytics, auth, dashboard, notes, permissions, roles, setup, users

router = APIRouter(prefix="/admin", include_in_schema=False, dependencies=[Depends(verify_csrf)])

for feature in (auth, dashboard, users, roles, permissions, notes, analytics, setup):
    router.include_router(feature.router)
