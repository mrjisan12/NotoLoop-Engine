import os
from types import SimpleNamespace

# Tests never use the developer's PostgreSQL server or bootstrap credentials.
os.environ.update(
    {
        "DATABASE_URL": "postgresql+asyncpg://test:test@localhost/test_unused",
        "SECRET_KEY": "test-jwt-secret-which-is-longer-than-32-characters",
        "ADMIN_SESSION_SECRET": "test-admin-session-secret-longer-than-32-characters",
        "SUPER_ADMIN_USERNAME": "admin",
        "SUPER_ADMIN_EMAIL": "admin@example.com",
        "SUPER_ADMIN_PASSWORD": "Local-test-admin-123",
        "ENVIRONMENT": "test",
        "SESSION_COOKIE_SECURE": "false",
        "AUTH_RATE_LIMIT_PER_MINUTE": "10",
    }
)

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.dependencies import get_db
from app.core.security import auth_rate_limiter
from app.db.base import Base
from app.main import create_application
from app.models import StudyLevel
from app.services.profiles import LEGACY_STUDY_LEVEL_NAMES
from app.services.storage import LocalStorage
from scripts.seed_initial_data import seed_initial_data


@pytest.fixture(autouse=True)
def reset_auth_limiter():
    auth_rate_limiter.attempts.clear()
    yield
    auth_rate_limiter.attempts.clear()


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
        db.add_all(StudyLevel(name=name) for name in LEGACY_STUDY_LEVEL_NAMES.values())
        admin = await seed_initial_data(db)
        admin_id = admin.id
    app = create_application(
        session_factory=factory, file_storage=LocalStorage(tmp_path / "storage")
    )

    async def override_db():
        async with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            yield SimpleNamespace(app=app, client=client, factory=factory, admin_id=admin_id)
    finally:
        await engine.dispose()
