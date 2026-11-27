from collections.abc import Mapping
from typing import Any

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.schemas.response import ApiResponse


def response(
    success: bool,
    message: str,
    status_code: int = 200,
    data: Any = None,
    *,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """Build the shared envelope and set the actual HTTP status code.

    Use a validated Pydantic schema for data. Returning JSONResponse directly
    bypasses FastAPI's response_model validation and filtering.
    """
    if status_code < 200 or status_code in (204, 205, 304):
        raise ValueError("Use a plain Response for HTTP statuses without a JSON body")
    body = ApiResponse[Any](success=success, message=message, status_code=status_code, data=data)
    return JSONResponse(
        status_code=status_code,
        content=jsonable_encoder(body),
        headers=headers,
    )
