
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

    # Email / Gmail SMTP configuration
    email_enabled: bool = False
    email_smtp_host: str = "smtp.gmail.com"
    email_smtp_port: int = Field(default=587, gt=0, le=65535)
    email_smtp_username: str = ""
    email_smtp_password: SecretStr = SecretStr("")
    email_from: str = ""
    email_from_name: str = "DocuMind AI"
    email_smtp_timeout: float = Field(default=15.0, gt=0, le=60)
    email_use_starttls: bool = True

    # Email verification security
    email_verification_code_expire_minutes: int = Field(
        default=10, gt=0, le=60
    )
    email_verification_resend_cooldown_seconds: int = Field(
        default=60, gt=0, le=3600
    )
    email_verification_max_attempts: int = Field(
        default=5, gt=0, le=20
    )

    # M-Pesa STK Push configuration
    mpesa_enabled: bool = False
    mpesa_environment: Literal["sandbox", "production"] = "sandbox"
    mpesa_consumer_key: SecretStr = SecretStr("")
    mpesa_consumer_secret: SecretStr = SecretStr("")
    mpesa_shortcode: str = ""
    mpesa_passkey: SecretStr = SecretStr("")
    mpesa_callback_url: str = ""

    # M-Pesa Transaction Status configuration
    mpesa_transaction_status_enabled: bool = False
    mpesa_initiator_name: str = ""
    mpesa_security_credential: SecretStr = SecretStr("")
    mpesa_transaction_status_result_url: str = ""
    mpesa_transaction_status_timeout_url: str = ""

    mpesa_timeout_seconds: float = Field(default=15.0, gt=0, le=60)

    @model_validator(mode="after")
    def validate_production_security(self):
        """Validate security and enabled integrations."""

        if self.environment.strip().lower() == "production":
            secret = self.secret_key.get_secret_value()

            if len(secret) < 32:
                raise ValueError(
                    "Production SECRET_KEY must contain "
                    "at least 32 characters."
                )

        # Email configuration
        if self.email_enabled:
            email_values = {
                "EMAIL_SMTP_USERNAME": self.email_smtp_username,
                "EMAIL_SMTP_PASSWORD": (
                    self.email_smtp_password.get_secret_value()
                ),
                "EMAIL_FROM": self.email_from,
            }

            missing_email_values = [
                name
                for name, value in email_values.items()
                if not value.strip()
            ]

            if missing_email_values:
                raise ValueError(
                    "Email delivery is enabled but required configuration "
                    f"is missing: {', '.join(missing_email_values)}."
                )

            if "@" not in self.email_from:
                raise ValueError(
                    "EMAIL_FROM must be a valid email address."
                )

            if self.email_use_starttls and self.email_smtp_port == 465:
                raise ValueError(
                    "STARTTLS should not be used with SMTP port 465. "
                    "Use port 587."
                )

        # M-Pesa configuration
        if self.mpesa_transaction_status_enabled and not self.mpesa_enabled:
            raise ValueError(
                "MPESA_TRANSACTION_STATUS_ENABLED requires "
                "MPESA_ENABLED=true."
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
                    "M-Pesa STK Push is enabled but required configuration "
                    f"is missing: {', '.join(missing)}."
                )

            callback_urls = {
                "MPESA_CALLBACK_URL": self.mpesa_callback_url,
            }

            if self.mpesa_transaction_status_enabled:
                transaction_status_values = {
                    "MPESA_INITIATOR_NAME": self.mpesa_initiator_name,
                    "MPESA_SECURITY_CREDENTIAL": (
                        self.mpesa_security_credential.get_secret_value()
                    ),
                    "MPESA_TRANSACTION_STATUS_RESULT_URL": (
                        self.mpesa_transaction_status_result_url
                    ),
                    "MPESA_TRANSACTION_STATUS_TIMEOUT_URL": (
                        self.mpesa_transaction_status_timeout_url
                    ),
                }

                missing.extend(
                    name
                    for name, value in transaction_status_values.items()
                    if not value.strip()
                )

                if missing:
                    raise ValueError(
                        "M-Pesa configuration is incomplete: "
                        f"{', '.join(missing)}."
                    )

                callback_urls.update({
                    "MPESA_TRANSACTION_STATUS_RESULT_URL": (
                        self.mpesa_transaction_status_result_url
                    ),
                    "MPESA_TRANSACTION_STATUS_TIMEOUT_URL": (
                        self.mpesa_transaction_status_timeout_url
                    ),
                })

            for name, url in callback_urls.items():
                parsed = urlsplit(url)

                if parsed.scheme != "https" or not parsed.hostname:
                    raise ValueError(
                        f"{name} must be a valid HTTPS URL."
                    )

        elif self.mpesa_transaction_status_enabled:
            raise ValueError(
                "Transaction Status requires M-Pesa STK Push to be enabled."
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
