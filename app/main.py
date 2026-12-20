from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.admin.router import router as admin_router
from app.api.dependencies import get_api_storage, get_db
from app.api.v1.router import api_router as v1_router
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.paths import APP_DIR, PROJECT_DIR
from app.db.session import AsyncSessionLocal, engine
from app.services.email import SMTPEmailSender
from app.services.my_resources import resolve_signed_resource_pdf
from app.services.storage import LocalStorage


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        # Release pooled database connections when the application stops.
        await engine.dispose()


def create_application(
    session_factory=AsyncSessionLocal, file_storage=None, email_sender=None
) -> FastAPI:
    app = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        openapi_url=f"{settings.API_V1_STR}/openapi.json",
        lifespan=lifespan,
    )

    if settings.CORS_ORIGINS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.CORS_ORIGINS,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    # All API v1 routes start with /api/v1.
    app.include_router(v1_router, prefix=settings.API_V1_STR)
    app.state.admin_session_factory = session_factory
    storage_root = settings.STORAGE_ROOT
    if not storage_root.is_absolute():
        storage_root = PROJECT_DIR / storage_root
    app.state.file_storage = (
        file_storage if file_storage is not None else LocalStorage(storage_root)
    )
    app.state.email_sender = email_sender if email_sender is not None else SMTPEmailSender()
    if isinstance(app.state.file_storage, LocalStorage):
        for folder in (
            "profile_photo",
            "logo",
            "store_banner",
            "resource_thumbnail",
            "resource_preview",
            "withdrawal_proof",
            "promo_popup",
            "blog_cover",
        ):
            directory = app.state.file_storage.root / folder
            directory.mkdir(parents=True, exist_ok=True)
            app.mount(
                f"/storage/{folder}",
                StaticFiles(directory=str(directory)),
                name=f"storage_{folder}",
            )
        (app.state.file_storage.root / "resource_pdf").mkdir(parents=True, exist_ok=True)

    @app.get("/downloads/resources/{token}", include_in_schema=False)
    async def download_signed_resource(
        token: str,
        db=Depends(get_db),
        storage=Depends(get_api_storage),
    ):
        pdf_bytes, filename = await resolve_signed_resource_pdf(db, token, storage)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.ADMIN_SESSION_SECRET.get_secret_value(),
        session_cookie="notoloop_admin",
        path="/admin",
        same_site="strict",
        https_only=settings.SESSION_COOKIE_SECURE,
        max_age=settings.ADMIN_SESSION_MAX_AGE,
    )
    app.mount("/static", StaticFiles(directory=str(APP_DIR / "static")), name="static")
    app.include_router(admin_router)

    # Use the shared JSON format for errors too.
    register_exception_handlers(app)

    return app


app = create_application()
