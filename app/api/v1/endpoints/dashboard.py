from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.auth import CurrentStudent
from app.api.dependencies import ApiStorage, DBSession
from app.core.responses import response
from app.schemas.dashboard import (
    AnalyticsSummaryRead,
    DashboardOverviewRead,
    PurchasedLibraryListData,
    TransactionHistoryData,
    WithdrawalCreateInput,
    WithdrawalListData,
    WithdrawalRead,
)
from app.schemas.response import ApiResponse
from app.services.dashboard import (
    create_withdrawal_request,
    get_creator_analytics,
    get_student_dashboard_overview,
    list_purchased_library,
    list_student_transactions,
    list_withdrawals,
)

router = APIRouter(
    responses={
        401: {"model": ApiResponse[None], "description": "Invalid or missing API/access token"},
        422: {"model": ApiResponse[dict], "description": "Request validation failed"},
    }
)


@router.get("/me/dashboard", response_model=ApiResponse[DashboardOverviewRead])
async def get_my_dashboard(user: CurrentStudent, db: DBSession) -> JSONResponse:
    """Return aggregated wallet, sales, earnings, follower, and completion stats for the student dashboard."""
    data = await get_student_dashboard_overview(db, user)
    return response(True, "Dashboard overview retrieved", 200, data, headers={"Cache-Control": "no-store"})


@router.get("/me/library", response_model=ApiResponse[PurchasedLibraryListData])
async def get_my_purchased_library(
    user: CurrentStudent, db: DBSession, storage: ApiStorage
) -> JSONResponse:
    """List notes purchased by the authenticated student with signed download URLs."""
    data = await list_purchased_library(db, user, storage)
    return response(True, "Purchased library retrieved", 200, data, headers={"Cache-Control": "no-store"})


@router.get("/me/analytics", response_model=ApiResponse[AnalyticsSummaryRead])
async def get_my_analytics(user: CurrentStudent, db: DBSession) -> JSONResponse:
    """Return creator note performance analytics (sales, downloads, earnings, ratings)."""
    data = await get_creator_analytics(db, user)
    return response(True, "Creator analytics retrieved", 200, data, headers={"Cache-Control": "no-store"})


@router.get("/me/transactions", response_model=ApiResponse[TransactionHistoryData])
async def get_my_transactions(user: CurrentStudent, db: DBSession) -> JSONResponse:
    """Return wallet balance and combined transaction history (sales, purchases, withdrawals)."""
    data = await list_student_transactions(db, user)
    return response(True, "Transaction history retrieved", 200, data, headers={"Cache-Control": "no-store"})


@router.get("/me/withdrawals", response_model=ApiResponse[WithdrawalListData])
async def get_my_withdrawals(
    user: CurrentStudent, db: DBSession, storage: ApiStorage
) -> JSONResponse:
    """List withdrawal requests and current wallet balance."""
    data = await list_withdrawals(db, user, storage)
    return response(True, "Withdrawals retrieved", 200, data, headers={"Cache-Control": "no-store"})


@router.post("/me/withdrawals", response_model=ApiResponse[WithdrawalRead], status_code=201)
async def submit_withdrawal(
    payload: WithdrawalCreateInput,
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """Submit a withdrawal request (requires policy acknowledgment, min BDT 100, and payout setup)."""
    data = await create_withdrawal_request(db, user, payload, storage)
    return response(True, "Withdrawal request submitted", 201, data, headers={"Cache-Control": "no-store"})
