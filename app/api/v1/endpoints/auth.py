from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.auth import CurrentStudent
from app.api.dependencies import DBSession
from app.core.config import settings
from app.core.responses import response
from app.core.security import auth_rate_limiter, create_access_token
from app.schemas.auth import LoginInput, LoginRead, SignupInput, UserRead
from app.schemas.response import ApiResponse
from app.services.auth import login_student, public_user, signup_student

router = APIRouter(
    responses={
        400: {"model": ApiResponse[None], "description": "Invalid referral or request"},
        401: {"model": ApiResponse[None], "description": "Invalid credentials or token"},
        409: {"model": ApiResponse[None], "description": "Username or email already registered"},
        422: {"model": ApiResponse[dict], "description": "Request validation failed"},
        429: {"model": ApiResponse[None], "description": "Too many authentication attempts"},
        503: {"model": ApiResponse[None], "description": "Registration is unavailable"},
    }
)


@router.post("/signup", response_model=ApiResponse[UserRead], status_code=201)
async def signup(payload: SignupInput, request: Request, db: DBSession) -> JSONResponse:
    auth_rate_limiter.check(request, "signup")
    user = await signup_student(db, payload)
    return response(True, "Student account created", 201, public_user(user))


@router.post("/login", response_model=ApiResponse[LoginRead])
async def login(payload: LoginInput, request: Request, db: DBSession) -> JSONResponse:
    auth_rate_limiter.check(request, "student-login")
    user = await login_student(db, payload.identifier, payload.password)
    data = LoginRead(
        access_token=create_access_token(user.id, user.password),
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=public_user(user),
    )
    return response(True, "Login successful", 200, data, headers={"Cache-Control": "no-store"})


@router.get("/me", response_model=ApiResponse[UserRead])
async def me(user: CurrentStudent) -> JSONResponse:
    return response(
        True, "Authenticated student", 200, public_user(user), headers={"Cache-Control": "no-store"}
    )
