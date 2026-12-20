import secrets

from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from app.core.paths import APP_DIR
from app.permissions.policies import can_admin, is_super_admin

templates = Jinja2Templates(directory=str(APP_DIR / "templates"))
templates.env.globals.update(can=can_admin, is_super_admin=is_super_admin)


def render(request: Request, template: str, *, status_code: int = 200, **context):
    token = request.session.setdefault("csrf_token", secrets.token_urlsafe(32))
    response = templates.TemplateResponse(
        request=request,
        name=f"admin/{template}",
        status_code=status_code,
        context={
            "admin_user": getattr(request.state, "admin_user", None),
            "unread_contact_count": getattr(request.state, "unread_contact_count", 0),
            "pending_notes_count": getattr(request.state, "pending_notes_count", 0),
            "pending_withdrawals_count": getattr(request.state, "pending_withdrawals_count", 0),
            "unread_suggestions_count": getattr(request.state, "unread_suggestions_count", 0),
            "csrf_token": token,
            "status_code": status_code,
            "flash": request.session.pop("flash", None),
            "errors": {},
            "values": {},
            **context,
        },
    )
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
        }
    )
    return response


def redirect(request: Request, route: str, message: str | None = None, **params):
    if message:
        request.session["flash"] = message
    return RedirectResponse(
        request.url_for(route, **params), status_code=303, headers={"Cache-Control": "no-store"}
    )
