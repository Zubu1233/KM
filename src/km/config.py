"""Settings from environment or a Git-ignored local file."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="KM_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: str = "local"
    database_url: str | None = None
    log_level: str = "INFO"
    reports_dir: str = "data/reports"

    def require_database_url(self) -> str:
        if not self.database_url:
            raise RuntimeError("KM_DATABASE_URL is not configured.")
        return self.database_url
