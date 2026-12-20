from fastapi import APIRouter, BackgroundTasks, Body, HTTPException, Request
from fastapi.responses import JSONResponse

from app.api.auth import CurrentStudent
from app.api.dependencies import ApiStorage, DBSession, EmailService
from app.core.config import settings
from app.core.responses import response
from app.core.security import auth_rate_limiter
from app.schemas.auth import (
    ChangePasswordInput,
    ForgotPasswordInput,
    LoginInput,
    LoginRead,
    LogoutInput,
    RefreshTokenInput,
    ResendOtpInput,
    ResetPasswordInput,
    SignupInput,
    SignupRead,
    UserRead,
    VerifyOtpInput,
    VerifyOtpRead,
)
from app.schemas.my_resources import AdminLoginInput, AdminLoginRead
from app.schemas.response import ApiResponse
from app.services.auth import (
    change_student_password,
    login_student,
    logout_student,
    public_user,
    refresh_student_tokens,
    request_password_reset,
    resend_otp_code,
    reset_student_password,
    signup_student,
    verify_signup_otp,
)
from app.services.my_resources import login_staff_api

REFRESH_COOKIE_NAME = "notoloop_refresh"

router = APIRouter(
    responses={
        400: {"model": ApiResponse[None], "description": "Invalid referral, OTP, or request"},
        401: {"model": ApiResponse[None], "description": "Invalid credentials or token"},
        403: {"model": ApiResponse[None], "description": "Account unverified or inactive"},
        409: {"model": ApiResponse[None], "description": "Username or email already registered"},
        422: {"model": ApiResponse[dict], "description": "Request validation failed"},
        429: {"model": ApiResponse[None], "description": "Too many requests"},
        503: {"model": ApiResponse[None], "description": "Registration or email unavailable"},
    }
)


def _set_refresh_cookie(res: JSONResponse, refresh_token: str, *, remember: bool = True) -> None:
    kwargs = {
        "key": REFRESH_COOKIE_NAME,
        "value": refresh_token,
        "httponly": True,
        "secure": settings.SESSION_COOKIE_SECURE,
        "samesite": "lax",
        "path": f"{settings.API_V1_STR}/auth",
    }
    if remember:
        kwargs["max_age"] = settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400
    res.set_cookie(**kwargs)


def _clear_refresh_cookie(res: JSONResponse) -> None:
    res.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=f"{settings.API_V1_STR}/auth",
        samesite="lax",
    )


def _token_payload(user, access_token: str, refresh_token: str, storage=None) -> LoginRead:
    return LoginRead(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        refresh_expires_in=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        user=public_user(user, storage),
    )


@router.post("/signup", response_model=ApiResponse[SignupRead], status_code=201)
async def signup(
    payload: SignupInput,
    request: Request,
    background_tasks: BackgroundTasks,
    db: DBSession,
    email_sender: EmailService,
    storage: ApiStorage,
) -> JSONResponse:
    """Register a student (free with NOTOFREE, otherwise BDT 100 fee required) and send a 6-digit OTP."""
    auth_rate_limiter.check(request, "signup")
    user, referral = await signup_student(
        db, payload, email_sender, background_tasks=background_tasks
    )
    payment_required = user.registration_payment_status == "payment_required"
    data = SignupRead(
        email=user.email,
        otp_expires_in=settings.OTP_EXPIRE_MINUTES * 60,
        resend_cooldown_seconds=settings.OTP_RESEND_COOLDOWN_SECONDS,
        referral_bonus_amount=referral.bonus_amount if referral else 0,
        payment_required=payment_required,
        signup_fee_amount=user.signup_fee_amount,
        registration_payment_status=user.registration_payment_status,
        user=public_user(user, storage),
    )
    msg = (
        f"Verification code sent to your email. A BDT {user.signup_fee_amount} registration fee applies to activate your account."
        if payment_required
        else "Verification code sent to your email. Enter the 6-digit OTP to complete registration."
    )
    return response(True, msg, 201, data)


@router.post("/verify-otp", response_model=ApiResponse[VerifyOtpRead])
async def verify_otp(
    payload: VerifyOtpInput,
    request: Request,
    background_tasks: BackgroundTasks,
    db: DBSession,
    email_sender: EmailService,
    storage: ApiStorage,
) -> JSONResponse:
    """Verify the 6-digit email OTP. Issues JWTs for free accounts or marks payment_required for unpaid accounts."""
    auth_rate_limiter.check(request, "verify-otp")
    user, access_token, refresh_token = await verify_signup_otp(
        db, payload, email_sender, background_tasks=background_tasks
    )
    if access_token is None or refresh_token is None:
        verify_data = VerifyOtpRead(
            payment_required=True,
            signup_fee_amount=user.signup_fee_amount,
            registration_payment_status=user.registration_payment_status,
            user=public_user(user, storage),
        )
        return response(
            True,
            f"Email verified. Complete the BDT {user.signup_fee_amount} registration payment to activate your account.",
            200,
            verify_data,
            headers={"Cache-Control": "no-store"},
        )

    verify_data = VerifyOtpRead(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        refresh_expires_in=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        payment_required=False,
        signup_fee_amount=user.signup_fee_amount,
        registration_payment_status=user.registration_payment_status,
        user=public_user(user, storage),
    )
    res = response(
        True,
        "Email verified and registration completed",
        200,
        verify_data,
        headers={"Cache-Control": "no-store"},
    )
    _set_refresh_cookie(res, refresh_token)
    return res


@router.post("/resend-otp", response_model=ApiResponse[None])
async def resend_otp(
    payload: ResendOtpInput,
    request: Request,
    db: DBSession,
    email_sender: EmailService,
) -> JSONResponse:
    """Resend a 6-digit OTP code with cooldown and rate limiting."""
    auth_rate_limiter.check(request, "resend-otp")
    await resend_otp_code(db, str(payload.email), payload.purpose, email_sender)
    return response(True, "If applicable, a new verification code has been sent to your email.", 200)


@router.post("/login", response_model=ApiResponse[LoginRead])
async def login(
    payload: LoginInput, request: Request, db: DBSession, storage: ApiStorage
) -> JSONResponse:
    """Authenticate a verified active student and issue access and refresh tokens."""
    auth_rate_limiter.check(request, "student-login")
    user, access_token, refresh_token = await login_student(
        db, payload.identifier, payload.password
    )
    res = response(
        True,
        "Login successful",
        200,
        _token_payload(user, access_token, refresh_token, storage),
        headers={"Cache-Control": "no-store"},
    )
    _set_refresh_cookie(res, refresh_token, remember=payload.remember_me)
    return res


@router.post("/staff-login", response_model=ApiResponse[AdminLoginRead])
async def staff_login(
    payload: AdminLoginInput, request: Request, db: DBSession
) -> JSONResponse:
    """Authenticate an active staff user (super_admin/moderator) and issue an admin Bearer token."""
    auth_rate_limiter.check(request, "admin-api-login")
    data = await login_staff_api(db, payload)
    return response(
        True, "Admin login successful", 200, data, headers={"Cache-Control": "no-store"}
    )


@router.post("/refresh", response_model=ApiResponse[LoginRead])
async def refresh(
    request: Request,
    db: DBSession,
    storage: ApiStorage,
    payload: RefreshTokenInput | None = Body(default=None),
) -> JSONResponse:
    """Rotate refresh token and issue a fresh access + refresh token pair."""
    raw_refresh = (payload.refresh_token if payload else None) or request.cookies.get(
        REFRESH_COOKIE_NAME
    )
    if not raw_refresh:
        raise HTTPException(401, "Refresh token is required", headers={"WWW-Authenticate": "Bearer"})
    user, access_token, new_refresh = await refresh_student_tokens(db, raw_refresh)
    res = response(
        True,
        "Token refreshed",
        200,
        _token_payload(user, access_token, new_refresh, storage),
        headers={"Cache-Control": "no-store"},
    )
    _set_refresh_cookie(res, new_refresh)
    return res


@router.post("/logout", response_model=ApiResponse[None])
async def logout(
    request: Request,
    db: DBSession,
    payload: LogoutInput | None = Body(default=None),
) -> JSONResponse:
    """Revoke the refresh token and clear the refresh cookie."""
    raw_refresh = (payload.refresh_token if payload else None) or request.cookies.get(
        REFRESH_COOKIE_NAME
    )
    await logout_student(db, raw_refresh)
    res = response(True, "Logged out successfully", 200, headers={"Cache-Control": "no-store"})
    _clear_refresh_cookie(res)
    return res


@router.post("/change-password", response_model=ApiResponse[LoginRead])
async def change_password(
    payload: ChangePasswordInput,
    request: Request,
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """Verify current password, update to new password, and refresh active session tokens."""
    auth_rate_limiter.check(request, "change-password")
    updated_user, access_token, raw_refresh = await change_student_password(db, user, payload)
    res = response(
        True,
        "Password updated successfully.",
        200,
        LoginRead(
            access_token=access_token,
            refresh_token=raw_refresh,
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            refresh_expires_in=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
            user=public_user(updated_user, storage),
        ),
        headers={"Cache-Control": "no-store"},
    )
    _set_refresh_cookie(res, raw_refresh)
    return res


@router.post("/forgot-password", response_model=ApiResponse[None])
async def forgot_password(
    payload: ForgotPasswordInput,
    request: Request,
    db: DBSession,
    email_sender: EmailService,
) -> JSONResponse:
    """Send a 6-digit password reset OTP if a verified active student account exists."""
    auth_rate_limiter.check(request, "forgot-password")
    await request_password_reset(db, str(payload.email), email_sender)
    return response(
        True,
        "If an account exists with this email, a password reset code has been sent.",
        200,
    )


@router.post("/reset-password", response_model=ApiResponse[None])
async def reset_password(
    payload: ResetPasswordInput, request: Request, db: DBSession
) -> JSONResponse:
    """Confirm the 6-digit reset OTP and update the student's password."""
    auth_rate_limiter.check(request, "reset-password")
    await reset_student_password(db, payload)
    res = response(
        True,
        "Password has been reset successfully. Please sign in with your new password.",
        200,
        headers={"Cache-Control": "no-store"},
    )
    _clear_refresh_cookie(res)
    return res


@router.post("/change-password", response_model=ApiResponse[LoginRead])
async def change_password(
    payload: ChangePasswordInput,
    request: Request,
    user: CurrentStudent,
    db: DBSession,
    storage: ApiStorage,
) -> JSONResponse:
    """Verify current password, update to new password, and refresh active session tokens."""
    auth_rate_limiter.check(request, "change-password")
    updated_user, access_token, raw_refresh = await change_student_password(db, user, payload)
    res = response(
        True,
        "Password updated successfully.",
        200,
        LoginRead(
            access_token=access_token,
            refresh_token=raw_refresh,
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            refresh_expires_in=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
            user=public_user(updated_user, storage),
        ),
        headers={"Cache-Control": "no-store"},
    )
    _set_refresh_cookie(res, raw_refresh)
    return res


@router.get("/me", response_model=ApiResponse[UserRead])
async def me(user: CurrentStudent, storage: ApiStorage) -> JSONResponse:
    """Return the current authenticated student and profile completion state."""
    return response(
        True,
        "Authenticated student",
        200,
        public_user(user, storage),
        headers={"Cache-Control": "no-store"},
    )
