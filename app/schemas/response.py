from typing import Generic, TypeVar

from pydantic import BaseModel, Field

DataT = TypeVar("DataT")


class ApiResponse(BaseModel, Generic[DataT]):
    """Shared JSON envelope for application endpoints."""

    success: bool
    message: str
    status_code: int = Field(ge=100, le=599)
    data: DataT | None = None
