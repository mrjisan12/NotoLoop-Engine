from fastapi import APIRouter, Depends

from app.admin.dependencies import verify_csrf
from app.admin.routes import (
    analytics,
    auth,
    chatbot_faqs,
    contact_requests,
    dashboard,
    notes,
    permissions,
    promo_popups,
    reviews,
    roles,
    setup,
    stores,
    suggestions,
    transactions,
    users,
    withdrawals,
)

router = APIRouter(prefix="/admin", include_in_schema=False, dependencies=[Depends(verify_csrf)])

for feature in (auth, dashboard, users, roles, permissions, notes, stores, reviews, withdrawals, analytics, promo_popups, suggestions, transactions, chatbot_faqs, contact_requests, setup):
    router.include_router(feature.router)
