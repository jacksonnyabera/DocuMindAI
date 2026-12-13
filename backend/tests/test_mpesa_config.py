import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings

def test_mpesa_configuration_defaults(monkeypatch):
    for name in (
        "MPESA_ENABLED",
        "MPESA_ENVIRONMENT",
        "MPESA_CONSUMER_KEY",
        "MPESA_CONSUMER_SECRET",
        "MPESA_SHORTCODE",
        "MPESA_PASSKEY",
        "MPESA_CALLBACK_URL",
        "MPESA_TRANSACTION_STATUS_ENABLED",
        "MPESA_INITIATOR_NAME",
        "MPESA_SECURITY_CREDENTIAL",
        "MPESA_TRANSACTION_STATUS_RESULT_URL",
        "MPESA_TRANSACTION_STATUS_TIMEOUT_URL",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.mpesa_enabled is False
    assert settings.mpesa_environment == "sandbox"
    assert settings.mpesa_consumer_key.get_secret_value() == ""
    assert settings.mpesa_consumer_secret.get_secret_value() == ""
    assert settings.mpesa_shortcode == ""
    assert settings.mpesa_passkey.get_secret_value() == ""
    assert settings.mpesa_callback_url == ""
    assert settings.mpesa_timeout_seconds == 15.0


def test_mpesa_credentials_are_stored_as_secrets():
    settings = Settings(
        _env_file=None,
        mpesa_consumer_key="test-consumer-key",
        mpesa_consumer_secret="test-consumer-secret",
        mpesa_passkey="test-passkey",
    )

    assert isinstance(settings.mpesa_consumer_key, SecretStr)
    assert isinstance(settings.mpesa_consumer_secret, SecretStr)
    assert isinstance(settings.mpesa_passkey, SecretStr)

    assert str(settings.mpesa_consumer_key) == "**********"
    assert str(settings.mpesa_consumer_secret) == "**********"
    assert str(settings.mpesa_passkey) == "**********"

    assert "test-consumer-key" not in repr(settings)
    assert "test-consumer-secret" not in repr(settings)
    assert "test-passkey" not in repr(settings)


def test_disabled_mpesa_allows_missing_credentials():
    settings = Settings(
        _env_file=None,
        mpesa_enabled=False,
    )

    assert settings.mpesa_enabled is False


def test_enabled_mpesa_requires_all_credentials():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            mpesa_enabled=True,
        )


def test_enabled_mpesa_accepts_valid_configuration():
    settings = Settings(
        _env_file=None,
        mpesa_enabled=True,
        mpesa_environment="sandbox",
        mpesa_consumer_key="sandbox-consumer-key",
        mpesa_consumer_secret="sandbox-consumer-secret",
        mpesa_shortcode="174379",
        mpesa_passkey="sandbox-passkey",
        mpesa_callback_url="https://example.com/api/payments/mpesa/callback",
        mpesa_initiator_name="test-initiator",
        mpesa_security_credential="test-encrypted-credential",
        mpesa_transaction_status_result_url=(
            "https://example.com/api/payments/mpesa/transaction-status/result"
        ),
        mpesa_transaction_status_timeout_url=(
            "https://example.com/api/payments/mpesa/transaction-status/timeout"
        ),
    )

    assert settings.mpesa_enabled is True
    assert settings.mpesa_environment == "sandbox"
    assert settings.mpesa_shortcode == "174379"


def test_enabled_mpesa_rejects_http_callback_url():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            mpesa_enabled=True,
            mpesa_consumer_key="consumer-key",
            mpesa_consumer_secret="consumer-secret",
            mpesa_shortcode="174379",
            mpesa_passkey="passkey",
            mpesa_callback_url="http://example.com/callback",
        )


def test_mpesa_timeout_must_be_positive():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            mpesa_timeout_seconds=0,
        )


def test_mpesa_timeout_cannot_exceed_sixty_seconds():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            mpesa_timeout_seconds=61,
        )
