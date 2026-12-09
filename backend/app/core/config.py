from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    app_name: str = "DocuMind AI"
    environment: str = "development"
    debug: bool = False
    log_level: str = "INFO"

    database_url: str = ""

    storage_dir: str = "storage"
    max_upload_size: int = 10 * 1024 * 1024
    max_pdf_pages: int = 100
    max_pdf_text_chars: int = 1_000_000

    secret_key: SecretStr = SecretStr("")
    access_token_expire_minutes: int = 30

    # LLM configuration
    llm_provider: str = "gemini"
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.5-flash"

    # M-Pesa Daraja configuration
    mpesa_enabled: bool = False
    mpesa_environment: Literal["sandbox", "production"] = "sandbox"
    mpesa_consumer_key: SecretStr = SecretStr("")
    mpesa_consumer_secret: SecretStr = SecretStr("")
    mpesa_shortcode: str = ""
    mpesa_passkey: SecretStr = SecretStr("")
    mpesa_callback_url: str = ""
    mpesa_timeout_seconds: float = Field(default=15.0, gt=0, le=60)

    @model_validator(mode="after")
    def validate_production_security(self):
        """Validate production security and enabled payment configuration."""

        if self.environment.strip().lower() == "production":
            secret = self.secret_key.get_secret_value()

            if len(secret) < 32:
                raise ValueError(
                    "Production SECRET_KEY must contain "
                    "at least 32 characters."
                )

        if self.mpesa_enabled:
            required_values = {
                "MPESA_CONSUMER_KEY": (
                    self.mpesa_consumer_key.get_secret_value()
                ),
                "MPESA_CONSUMER_SECRET": (
                    self.mpesa_consumer_secret.get_secret_value()
                ),
                "MPESA_SHORTCODE": self.mpesa_shortcode,
                "MPESA_PASSKEY": self.mpesa_passkey.get_secret_value(),
                "MPESA_CALLBACK_URL": self.mpesa_callback_url,
            }

            missing = [
                name
                for name, value in required_values.items()
                if not value.strip()
            ]

            if missing:
                raise ValueError(
                    "M-Pesa is enabled but required configuration "
                    f"is missing: {', '.join(missing)}."
                )

            callback = urlsplit(self.mpesa_callback_url)

            if callback.scheme != "https" or not callback.hostname:
                raise ValueError(
                    "MPESA_CALLBACK_URL must be a valid HTTPS URL."
                )

        storage_path = Path(self.storage_dir)

        if not storage_path.is_absolute():
            backend_root = Path(__file__).resolve().parents[2]
            self.storage_dir = str(
                (backend_root / storage_path).resolve()
            )

        return self

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
