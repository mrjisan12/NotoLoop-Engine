from time import time

from fastapi import APIRouter, Request

from app.admin.dependencies import AdminDB
from app.admin.templating import redirect, render
from app.core.security import auth_rate_limiter, password_fingerprint
from app.permissions.policies import is_staff
from app.services.auth import authenticate_credentials

router = APIRouter()


@router.get("/login", name="admin_login")
async def login_page(request: Request):
    return render(request, "login.html", title="Sign in")


@router.post("/login", name="admin_login_submit")
async def login_submit(request: Request, db: AdminDB):
    auth_rate_limiter.check(request, "admin-login")
    form = await request.form()
    username, password = form.get("username", ""), form.get("password", "")
    user = None
    if isinstance(username, str) and isinstance(password, str) and len(username) <= 255:
        user = await authenticate_credentials(db, username, password)
    if user is None or not is_staff(user):
        return render(
            request,
            "login.html",
            title="Sign in",
            status_code=400,
            error="Invalid credentials or account unavailable.",
            values={"username": username if isinstance(username, str) else ""},
        )
    request.session.clear()
    request.session.update(
        {
            "admin_id": user.id,
            "issued_at": int(time()),
            "stamp": password_fingerprint(user.password),
        }
    )
    return redirect(request, "admin_dashboard")


@router.post("/logout", name="admin_logout")
async def logout(request: Request):
    request.session.clear()
    return redirect(request, "admin_login")
