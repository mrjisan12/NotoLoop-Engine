from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies import DBSession
from app.core.config import settings
from app.core.responses import response
from app.schemas.health import DatabaseHealthData, HealthData
from app.schemas.response import ApiResponse

router = APIRouter()


@router.get("/health", response_model=ApiResponse[HealthData])
async def health_check() -> JSONResponse:
    """Check that the API is running; does not check the database."""
    data = HealthData(
        status="healthy",
        project_name=settings.PROJECT_NAME,
        version=settings.VERSION,
        environment=settings.ENVIRONMENT,
    )
    return response(True, "API is healthy", 200, data)


@router.get(
    "/health/db",
    response_model=ApiResponse[DatabaseHealthData],
    responses={503: {"model": ApiResponse[None], "description": "Database unavailable"}},
)
async def database_health_check(db: DBSession) -> JSONResponse:
    """Run a read-only query to verify the PostgreSQL connection."""
    try:
        await db.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError, TimeoutError):
        # Keep credentials and driver error details out of the API response.
        raise HTTPException(
            status_code=503,
            detail="Database connection failed. Check DATABASE_URL and PostgreSQL.",
        ) from None

    data = DatabaseHealthData(status="connected")
    return response(True, "Database is connected", 200, data)
