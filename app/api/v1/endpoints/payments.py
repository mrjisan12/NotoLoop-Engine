from fastapi import APIRouter, BackgroundTasks, Query, Request
from fastapi.responses import JSONResponse

from app.api.auth import CurrentStudent
from app.api.dependencies import DBSession, EmailService
from app.core.responses import response
from app.schemas.payments import (
    EpsPaymentInitInput,
    EpsPaymentInitRead,
    EpsPaymentVerifyRead,
    PaymentHistoryListData,
)
from app.schemas.response import ApiResponse
from app.services.eps_payment import (
    initialize_eps_payment,
    list_my_payment_history,
    verify_eps_payment,
)

router = APIRouter(
    responses={
        401: {"model": ApiResponse[None], "description": "Invalid or missing API/access token"},
        404: {"model": ApiResponse[None], "description": "Resource or transaction not found"},
        422: {"model": ApiResponse[dict], "description": "Request validation failed"},
    }
)


@router.post("/eps/init", response_model=ApiResponse[EpsPaymentInitRead])
async def eps_init_payment(
    payload: EpsPaymentInitInput,
    request: Request,
    user: CurrentStudent,
    db: DBSession,
) -> JSONResponse:
    """Initialize an EPS checkout session for purchasing a published note."""
    client_ip = request.client.host if request.client else "127.0.0.1"
    data = await initialize_eps_payment(db, user, payload.resource_slug, client_ip=client_ip)
    return response(
        True,
        "Payment initialized" if not data.is_free_unlock else "Free note unlocked",
        200,
        data,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/eps/verify", response_model=ApiResponse[EpsPaymentVerifyRead])
async def eps_verify_payment(
    user: CurrentStudent,
    db: DBSession,
    email_sender: EmailService,
    background_tasks: BackgroundTasks,
    merchant_transaction_id: str = Query(min_length=6, max_length=64),
    callback_status: str | None = Query(default=None, max_length=20),
) -> JSONResponse:
    """Verify an EPS transaction with CheckMerchantTransactionStatus and unlock the note."""
    data = await verify_eps_payment(
        db,
        user,
        merchant_transaction_id,
        callback_status=callback_status,
        email_sender=email_sender,
        background_tasks=background_tasks,
    )
    return response(
        data.unlocked,
        "Payment verified and note unlocked"
        if data.unlocked
        else (data.error_message or "Payment not completed"),
        200,
        data,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/history", response_model=ApiResponse[PaymentHistoryListData])
async def get_payment_history(user: CurrentStudent, db: DBSession) -> JSONResponse:
    """List EPS payment attempts and receipts for the authenticated student."""
    data = await list_my_payment_history(db, user)
    return response(
        True,
        "Payment history retrieved",
        200,
        data,
        headers={"Cache-Control": "no-store"},
    )
