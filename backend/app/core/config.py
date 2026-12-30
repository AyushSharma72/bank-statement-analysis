from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    app_name: str = "Bank Statement Spend Analyzer"
    env: str = "development"
    log_level: str = "INFO"
    redis_url: str = "redis://redis:6379/0"
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:3000"]
    max_upload_bytes: int = 10 * 1024 * 1024  # 10 MB
    max_pdf_pages: int = 100

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
