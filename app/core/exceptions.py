import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import Response

from app.core.responses import response

logger = logging.getLogger(__name__)


async def http_exception_handler(request: Request, exc: HTTPException) -> Response:
    if request.url.path == "/admin" or request.url.path.startswith("/admin/"):
        from starlette.responses import RedirectResponse

        from app.admin.templating import render

        if exc.status_code == 303:
            return RedirectResponse(exc.headers["Location"], status_code=303)
        result = render(
            request,
            "error.html",
            title="Request unavailable",
            status_code=exc.status_code,
            message=str(exc.detail),
        )
        result.headers.update(exc.headers or {})
        return result
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    data = None if isinstance(exc.detail, str) else exc.detail
    return response(False, message, exc.status_code, data, headers=exc.headers)


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> Response:
    if request.url.path.startswith("/admin/"):
        from app.admin.templating import render

        return render(
            request,
            "error.html",
            title="Invalid request",
            status_code=422,
            message="Please check the URL and form values and try again.",
        )
    # Omit raw input and context: they can contain passwords or other secrets.
    errors = [
        {"location": error["loc"], "message": error["msg"], "type": error["type"]}
        for error in exc.errors()
    ]
    return response(False, "Validation failed", 422, {"errors": errors})


async def unexpected_exception_handler(request: Request, exc: Exception) -> Response:
    logger.error("Unhandled application error", exc_info=(type(exc), exc, exc.__traceback__))
    if request.url.path == "/admin" or request.url.path.startswith("/admin/"):
        from app.admin.templating import render

        return render(
            request,
            "error.html",
            title="Something went wrong",
            status_code=500,
            message="Something went wrong. Please try again later.",
        )
    return response(False, "Internal server error", 500)


def register_exception_handlers(application: FastAPI) -> None:
    application.add_exception_handler(HTTPException, http_exception_handler)
    application.add_exception_handler(RequestValidationError, validation_exception_handler)
    application.add_exception_handler(Exception, unexpected_exception_handler)
