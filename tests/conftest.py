import os
import re
from types import SimpleNamespace

# Tests never use the developer's PostgreSQL server or bootstrap credentials.
os.environ.update(
    {
        "DATABASE_URL": "postgresql+asyncpg://test:test@localhost/test_unused",
        "SECRET_KEY": "test-jwt-secret-which-is-longer-than-32-characters",
        "ADMIN_SESSION_SECRET": "test-admin-session-secret-longer-than-32-characters",
        "API_TOKEN": "1234",
        "SUPER_ADMIN_USERNAME": "admin",
        "SUPER_ADMIN_EMAIL": "admin@example.com",
        "SUPER_ADMIN_PASSWORD": "Local-test-admin-123",
        "ENVIRONMENT": "test",
        "SESSION_COOKIE_SECURE": "false",
        "AUTH_RATE_LIMIT_PER_MINUTE": "10",
        "EMAIL_ENABLED": "false",
    }
)

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.dependencies import get_db
from app.core.cache import response_cache
from app.core.security import auth_rate_limiter
from app.db.base import Base
from app.main import create_application
from app.services.storage import LocalStorage
from scripts.seed_initial_data import seed_initial_data


class MemoryEmailSender:
    def __init__(self):
        self.sent: list[dict] = []

    async def send(self, *, to_email: str, subject: str, text_body: str, html_body: str) -> None:
        self.sent.append(
            {
                "to_email": to_email,
                "subject": subject,
                "text_body": text_body,
                "html_body": html_body,
            }
        )

    def latest_otp(self, to_email: str) -> str:
        for item in reversed(self.sent):
            if item["to_email"] == to_email:
                match = re.search(r"\b(\d{6})\b", item["text_body"])
                if match:
                    return match.group(1)
        raise AssertionError(f"No 6-digit OTP email found for {to_email}")


@pytest.fixture(autouse=True)
def reset_auth_limiter():
    auth_rate_limiter.attempts.clear()
    response_cache.clear()
    yield
    auth_rate_limiter.attempts.clear()
    response_cache.clear()


@pytest_asyncio.fixture
async def auth_app(tmp_path):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def enable_foreign_keys(connection, _):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with factory() as db:
        admin = await seed_initial_data(db)
        admin_id = admin.id
    email_sender = MemoryEmailSender()
    app = create_application(
        session_factory=factory,
        file_storage=LocalStorage(tmp_path / "storage"),
        email_sender=email_sender,
    )

    async def override_db():
        async with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            yield SimpleNamespace(
                app=app,
                client=client,
                factory=factory,
                admin_id=admin_id,
                email_sender=email_sender,
            )
    finally:
        await engine.dispose()
