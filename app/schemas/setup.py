from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class SetupInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=150)
    is_active: bool = True


class DocumentTypeInput(SetupInput):
    slug: str | None = Field(default=None, max_length=60, pattern=r"^[a-z0-9_]+$")
    description: str | None = Field(default=None, max_length=255)
    sort_order: int = Field(default=0, ge=0, le=9999)

    @field_validator("slug", mode="before")
    @classmethod
    def normalize_slug(cls, value):
        if not isinstance(value, str):
            return value
        cleaned = value.strip().lower()
        return cleaned or None


class ReferralCodeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    code: str = Field(min_length=2, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    description: str | None = Field(default=None, max_length=255)
    bonus_amount: int = Field(default=0, ge=0, le=100000)
    max_uses: int | None = Field(default=None, ge=1)
    is_active: bool = True

    @field_validator("code", mode="after")
    @classmethod
    def uppercase_code(cls, value: str) -> str:
        return value.upper()


class StudyLevelInput(SetupInput):
    code: str = Field(min_length=1, max_length=30, pattern=r"^[a-z][a-z0-9_]*$")
    subtitle: str | None = Field(default=None, max_length=200)
    badge: str | None = Field(default=None, max_length=80)
    sort_order: int = Field(default=0, ge=0, le=9999)

    @field_validator("code", mode="before")
    @classmethod
    def normalize_code(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


class InstitutionFormInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    study_level_id: int = Field(gt=0)
    slug: str | None = Field(default=None, max_length=80, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=2, max_length=200)
    short_name: str | None = Field(default=None, max_length=50)
    category: str | None = Field(default=None, max_length=100)
    location: str | None = Field(default=None, max_length=150)
    is_popular: bool = False
    is_verified: bool = True
    is_active: bool = True

    @field_validator("slug", mode="before")
    @classmethod
    def normalize_slug(cls, value):
        if not isinstance(value, str):
            return value
        cleaned = value.strip().lower()
        return cleaned or None


class StudyLevelRead(BaseModel):
    id: int
    code: str
    label: str
    subtitle: str | None = None
    badge: str | None = None
    sort_order: int = 0
    is_active: bool = True


class StudyLevelListData(BaseModel):
    total: int
    items: list[StudyLevelRead]


class InstitutionRead(BaseModel):
    id: int
    slug: str
    study_level_id: int
    study_level: str
    name: str
    short_name: str | None = None
    category: str | None = None
    location: str | None = None
    logo: str | None = None
    logo_url: str | None = None
    is_popular: bool = False
    is_verified: bool = True
    is_active: bool = True


class DocumentTypeRead(BaseModel):
    id: int
    slug: str
    name: str
    description: str | None = None
    sort_order: int = 0
    is_active: bool = True


class DocumentTypeListData(BaseModel):
    total: int
    items: list[DocumentTypeRead]


class InstitutionListData(BaseModel):
    study_level: str | None = None
    total: int
    items: list[InstitutionRead]


class SubjectRead(BaseModel):
    id: int
    name: str
    is_active: bool


class SubjectListData(BaseModel):
    total: int
    items: list[SubjectRead]


class InstitutionSuggestInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    study_level: str | None = Field(default=None, min_length=1, max_length=30)
    study_level_id: int | None = Field(default=None, gt=0)
    name: str = Field(min_length=2, max_length=200)
    short_name: str | None = Field(default=None, max_length=50)
    category: str | None = Field(default=None, max_length=100)
    location: str | None = Field(default=None, max_length=150)

    @field_validator("study_level", mode="before")
    @classmethod
    def normalize_study_level(cls, value):
        if isinstance(value, str):
            cleaned = value.strip().lower()
            return cleaned or None
        return value

    @model_validator(mode="after")
    def require_study_level(self):
        if not self.study_level and self.study_level_id is None:
            raise ValueError("Provide either study_level or study_level_id")
        return self
