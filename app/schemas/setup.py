from pydantic import BaseModel, ConfigDict, Field, field_validator


class SetupInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=150)
    is_active: bool = True


class UniversityInput(SetupInput):
    name: str = Field(min_length=1, max_length=200)
    acronym: str | None = Field(default=None, max_length=30)

    @field_validator("acronym")
    @classmethod
    def normalize_acronym(cls, value):
        return value.upper() if value else None
