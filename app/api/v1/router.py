from fastapi import APIRouter, Depends

from app.api.dependencies import verify_api_token
from app.api.v1.endpoints import academic, auth, health, stores, users

api_router = APIRouter(dependencies=[Depends(verify_api_token)])

# Register each API feature here.
api_router.include_router(health.router, tags=["Health"])
api_router.include_router(auth.router, prefix="/auth", tags=["Student authentication"])
api_router.include_router(academic.router, tags=["Academic setup & institutions"])
api_router.include_router(users.router, prefix="/users", tags=["Student profile, payouts & store"])
api_router.include_router(stores.router, prefix="/stores", tags=["Public storefronts"])
