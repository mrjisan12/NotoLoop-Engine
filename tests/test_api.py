from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.config import settings
from app.core.responses import response
from app.main import create_application


@pytest.fixture
def application():
    return create_application()


def test_health(application):
    with TestClient(application) as client:
        missing = client.get(f"{settings.API_V1_STR}/health")
        assert missing.status_code == 401
        result = client.get(
            f"{settings.API_V1_STR}/health",
            headers={"X-API-Token": settings.API_TOKEN.get_secret_value()},
        )
    assert result.status_code == 200
    assert result.json() == {
        "success": True,
        "message": "API is healthy",
        "status_code": 200,
        "data": {
            "status": "healthy",
            "project_name": settings.PROJECT_NAME,
            "version": settings.VERSION,
            "environment": settings.ENVIRONMENT,
        },
    }


def test_helper_sets_actual_http_status_and_encodes_schema(application):
    class ExampleData(BaseModel):
        created_at: datetime

    @application.get("/test-created")
    def created():
        return response(
            True, "Created", 201, ExampleData(created_at=datetime(2026, 1, 1, tzinfo=UTC))
        )

    with TestClient(application) as client:
        result = client.get("/test-created")
    assert result.status_code == result.json()["status_code"] == 201
    assert result.json()["data"] == {"created_at": "2026-01-01T00:00:00Z"}


@pytest.mark.parametrize("path", ["/missing", "/health"])
def test_missing_route_uses_envelope(application, path):
    with TestClient(application) as client:
        result = client.get(path)
    assert result.status_code == 404
    assert result.json() == {
        "success": False,
        "message": "Not Found",
        "status_code": 404,
        "data": None,
    }


def test_http_exception_preserves_headers(application):
    @application.get("/test-auth")
    def protected():
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})

    with TestClient(application) as client:
        result = client.get("/test-auth")
    assert result.status_code == 401
    assert result.headers["www-authenticate"] == "Bearer"
    assert result.json()["message"] == "Authentication required"
    assert result.json()["success"] is False


def test_validation_errors_omit_raw_input(application):
    @application.get("/test-validation")
    def validate(count: int):
        return response(True, "OK", 200, count)

    with TestClient(application) as client:
        result = client.get("/test-validation", params={"count": "private-value"})
    assert result.status_code == 422
    body = result.json()
    assert body["status_code"] == 422
    assert body["success"] is False
    assert body["data"]["errors"][0]["location"] == ["query", "count"]
    assert "private-value" not in result.text


def test_unexpected_error_is_generic(application):
    @application.get("/test-error")
    def crash():
        raise RuntimeError("private exception details")

    with TestClient(application, raise_server_exceptions=False) as client:
        result = client.get("/test-error")
    assert result.status_code == 500
    assert result.json() == {
        "success": False,
        "message": "Internal server error",
        "status_code": 500,
        "data": None,
    }


def test_openapi_documents_health_schema(application):
    with TestClient(application) as client:
        result = client.get(f"{settings.API_V1_STR}/openapi.json")
        assert client.get("/docs").status_code == 200
    assert result.status_code == 200
    schema = result.json()
    assert "/health" not in schema["paths"]
    path = f"{settings.API_V1_STR}/health"
    ref = schema["paths"][path]["get"]["responses"]["200"]["content"]["application/json"]["schema"][
        "$ref"
    ]
    envelope = schema["components"]["schemas"][ref.rsplit("/", 1)[1]]
    assert set(envelope["properties"]) == {"success", "message", "status_code", "data"}
