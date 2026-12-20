from fastapi import APIRouter, Depends

from app.api.dependencies import verify_api_token
from app.api.v1.endpoints import (
    academic,
    admin_moderation,
    auth,
    blogs,
    chatbot,
    dashboard,
    health,
    my_resources,
    payments,
    resources,
    stores,
    users,
)

api_router = APIRouter(dependencies=[Depends(verify_api_token)])

# Register each API feature here.
api_router.include_router(health.router, tags=["Health"])
api_router.include_router(auth.router, prefix="/auth", tags=["Student authentication"])
api_router.include_router(academic.router, tags=["Academic setup & institutions"])
api_router.include_router(users.router, prefix="/users", tags=["Student profile, payouts & store"])
api_router.include_router(dashboard.router, prefix="/users", tags=["Student dashboard, library & withdrawals"])
api_router.include_router(stores.router, prefix="/stores", tags=["Public storefronts"])
api_router.include_router(resources.router, prefix="/resources", tags=["Public marketplace resources"])
api_router.include_router(my_resources.router, prefix="/my-resources", tags=["Creator uploads & resources"])
api_router.include_router(admin_moderation.router, prefix="/admin", tags=["Admin moderation"])
api_router.include_router(payments.router, prefix="/payments", tags=["EPS payment gateway"])
api_router.include_router(blogs.public_router, prefix="/blogs", tags=["Public academic blog"])
api_router.include_router(blogs.my_router, prefix="/my-blogs", tags=["Student blog management"])
api_router.include_router(chatbot.router, prefix="/chatbot", tags=["AI Chatbot knowledge base"])
