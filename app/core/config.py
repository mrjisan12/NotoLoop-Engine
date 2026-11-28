from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.paths import PROJECT_DIR


class Settings(BaseSettings):
    PROJECT_NAME: str = "Core API"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: str = "development"
    DATABASE_URL: SecretStr
    SECRET_KEY: SecretStr = Field(min_length=32)
    ADMIN_SESSION_SECRET: SecretStr = Field(min_length=32)
    API_TOKEN: SecretStr = Field(default=SecretStr("1234"), min_length=1)
    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=30, ge=1, le=1440)
    ADMIN_SESSION_MAX_AGE: int = Field(default=28800, ge=60)
    SESSION_COOKIE_SECURE: bool = False
    AUTH_RATE_LIMIT_PER_MINUTE: int = Field(default=10, ge=1)
    SUPER_ADMIN_USERNAME: str = "admin"
    SUPER_ADMIN_EMAIL: str = "admin@example.com"
    SUPER_ADMIN_PASSWORD: SecretStr | None = None
    STORAGE_ROOT: Path = PROJECT_DIR / "storage"
    PROFILE_PHOTO_MAX_BYTES: int = Field(default=5 * 1024 * 1024, ge=1024)

    @model_validator(mode="after")
    def validate_security_settings(self):
        if self.SECRET_KEY == self.ADMIN_SESSION_SECRET:
            raise ValueError("Use different secrets for JWT and admin sessions")
        if self.ENVIRONMENT == "production" and not self.SESSION_COOKIE_SECURE:
            raise ValueError("SESSION_COOKIE_SECURE must be true in production")
        return self

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
    )


settings = Settings()
