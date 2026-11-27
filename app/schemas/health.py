from typing import Literal

from pydantic import BaseModel


class HealthData(BaseModel):
    status: Literal["healthy"]
    project_name: str
    version: str
    environment: str


class DatabaseHealthData(BaseModel):
    status: Literal["connected"]
    database: Literal["postgresql"] = "postgresql"
