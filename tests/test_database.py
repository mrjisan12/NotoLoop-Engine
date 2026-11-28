from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api import dependencies
from app.api.dependencies import get_db
from app.core.config import settings
from app.main import create_application


@pytest.fixture
def application():
    return create_application()


API_HEADERS = {"X-API-Token": settings.API_TOKEN.get_secret_value()}


def test_database_health_runs_read_only_query(application):
    db = MagicMock(spec=AsyncSession)
    application.dependency_overrides[get_db] = lambda: db

    with TestClient(application) as client:
        result = client.get(f"{settings.API_V1_STR}/health/db", headers=API_HEADERS)

    assert result.status_code == 200
    assert result.json() == {
        "success": True,
        "message": "Database is connected",
        "status_code": 200,
        "data": {"status": "connected", "database": "postgresql"},
    }
    assert str(db.execute.call_args.args[0]) == "SELECT 1"
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        OperationalError("SELECT 1", {}, Exception("password=private-password host=private-host")),
        TimeoutError("Connection timed out"),
        ConnectionRefusedError("Connection refused"),
    ],
)
def test_unavailable_database_returns_503_without_driver_details(application, error):
    db = MagicMock(spec=AsyncSession)
    db.execute.side_effect = error
    application.dependency_overrides[get_db] = lambda: db

    with TestClient(application) as client:
        result = client.get(f"{settings.API_V1_STR}/health/db", headers=API_HEADERS)

    assert result.status_code == 503
    assert result.json() == {
        "success": False,
        "message": "Database connection failed. Check DATABASE_URL and PostgreSQL.",
        "status_code": 503,
        "data": None,
    }
    assert "private-password" not in result.text
    assert "private-host" not in result.text


def test_liveness_does_not_require_a_database(application):
    def unavailable_db():
        raise AssertionError("Liveness must not request a database session")

    application.dependency_overrides[get_db] = unavailable_db

    with TestClient(application) as client:
        result = client.get(f"{settings.API_V1_STR}/health", headers=API_HEADERS)

    assert result.status_code == 200


@pytest.mark.parametrize("failed_request", [False, True])
async def test_session_cleanup_rolls_back_uncommitted_changes(monkeypatch, failed_request):
    # An isolated in-memory database verifies transaction cleanup without
    # connecting to or modifying the user's PostgreSQL database.
    test_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with test_engine.begin() as connection:
            await connection.execute(text("CREATE TABLE cleanup_example (id INTEGER)"))

        monkeypatch.setattr(dependencies, "AsyncSessionLocal", async_sessionmaker(bind=test_engine))
        dependency = get_db()
        db = await anext(dependency)
        await db.execute(text("INSERT INTO cleanup_example (id) VALUES (1)"))

        if failed_request:
            with pytest.raises(RuntimeError, match="Request failed"):
                await dependency.athrow(RuntimeError("Request failed"))
        else:
            await dependency.aclose()

        async with test_engine.connect() as connection:
            assert await connection.scalar(text("SELECT COUNT(*) FROM cleanup_example")) == 0
    finally:
        await test_engine.dispose()


def test_database_check_is_documented(application):
    with TestClient(application) as client:
        schema = client.get(f"{settings.API_V1_STR}/openapi.json").json()

    endpoint = schema["paths"][f"{settings.API_V1_STR}/health/db"]["get"]
    assert "200" in endpoint["responses"]
    assert "503" in endpoint["responses"]
