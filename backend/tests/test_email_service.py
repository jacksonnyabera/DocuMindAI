from unittest.mock import MagicMock, patch

import pytest
from pydantic import SecretStr

from app.core.config import settings
from app.services.email_service import (
    EmailDeliveryError,
    send_verification_email,
)


@pytest.fixture
def email_settings(monkeypatch):
    monkeypatch.setattr(settings, "email_enabled", True)
    monkeypatch.setattr(settings, "email_smtp_host", "smtp.gmail.com")
    monkeypatch.setattr(settings, "email_smtp_port", 587)
    monkeypatch.setattr(settings, "email_smtp_username", "test@gmail.com")
    monkeypatch.setattr(
        settings,
        "email_smtp_password",
        SecretStr("test-app-password"),
    )
    monkeypatch.setattr(settings, "email_from", "test@gmail.com")
    monkeypatch.setattr(settings, "email_from_name", "DocuMind AI")
    monkeypatch.setattr(settings, "email_smtp_timeout", 15.0)
    monkeypatch.setattr(settings, "email_use_starttls", True)
    monkeypatch.setattr(
        settings,
        "email_verification_code_expire_minutes",
        10,
    )


def make_smtp_mock():
    """Create an SMTP mock with a successful context manager."""
    smtp = MagicMock()
    smtp.send_message.return_value = {}

    smtp_context = MagicMock()
    smtp_context.__enter__.return_value = smtp
    smtp_context.__exit__.return_value = False

    return smtp, smtp_context


@patch("app.services.email_service.smtplib.SMTP")
def test_sends_verification_email_using_starttls(
    mock_smtp,
    email_settings,
):
    smtp, smtp_context = make_smtp_mock()
    mock_smtp.return_value = smtp_context

    send_verification_email(
        recipient_email="user@example.com",
        recipient_name="Jackson",
        verification_code="123456",
    )

    mock_smtp.assert_called_once_with(
        "smtp.gmail.com",
        587,
        timeout=15.0,
    )

    smtp.ehlo.assert_called()
    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with(
        "test@gmail.com",
        "test-app-password",
    )
    smtp.send_message.assert_called_once()

    message = smtp.send_message.call_args.args[0]

    assert message["To"] == "user@example.com"
    assert message["From"] is not None
    assert message["Subject"] == (
        "Verify your DocuMind AI email address"
    )
    assert "123456" in message.get_body(
        preferencelist=("plain",)
    ).get_content()


def test_rejects_email_when_delivery_disabled(monkeypatch):
    monkeypatch.setattr(settings, "email_enabled", False)

    with pytest.raises(EmailDeliveryError, match="disabled"):
        send_verification_email(
            "user@example.com",
            "Jackson",
            "123456",
        )


@pytest.mark.parametrize(
    "verification_code",
    [
        "12345",
        "1234567",
        "abcdef",
        "12 456",
        "",
    ],
)
def test_rejects_invalid_verification_code(
    email_settings,
    verification_code,
):
    with pytest.raises(ValueError, match="six digits"):
        send_verification_email(
            "user@example.com",
            "Jackson",
            verification_code,
        )


@pytest.mark.parametrize(
    "recipient_email",
    [
        "",
        "user@example.com\nBcc: attacker@example.com",
        "user@example.com\r\n",
    ],
)
def test_rejects_invalid_recipient(
    email_settings,
    recipient_email,
):
    with pytest.raises(ValueError, match="recipient"):
        send_verification_email(
            recipient_email,
            "Jackson",
            "123456",
        )


@patch("app.services.email_service.smtplib.SMTP")
def test_wraps_smtp_connection_failure(
    mock_smtp,
    email_settings,
):
    mock_smtp.side_effect = OSError("SMTP connection failed")

    with pytest.raises(
        EmailDeliveryError,
        match="Unable to send",
    ):
        send_verification_email(
            "user@example.com",
            "Jackson",
            "123456",
        )


@patch("app.services.email_service.smtplib.SMTP")
def test_wraps_smtp_authentication_failure(
    mock_smtp,
    email_settings,
):
    smtp, smtp_context = make_smtp_mock()
    smtp.login.side_effect = __import__("smtplib").SMTPAuthenticationError(
        535,
        b"Authentication failed",
    )
    mock_smtp.return_value = smtp_context

    with pytest.raises(
        EmailDeliveryError,
        match="Unable to send",
    ):
        send_verification_email(
            "user@example.com",
            "Jackson",
            "123456",
        )


@patch("app.services.email_service.smtplib.SMTP")
def test_rejects_recipient_refused_by_smtp(
    mock_smtp,
    email_settings,
):
    smtp, smtp_context = make_smtp_mock()
    smtp.send_message.return_value = {
        "user@example.com": (550, b"Mailbox unavailable")
    }
    mock_smtp.return_value = smtp_context

    with pytest.raises(
        EmailDeliveryError,
        match="rejected",
    ):
        send_verification_email(
            "user@example.com",
            "Jackson",
            "123456",
        )


@patch("app.services.email_service.smtplib.SMTP_SSL")
def test_supports_smtp_ssl(
    mock_smtp_ssl,
    monkeypatch,
    email_settings,
):
    monkeypatch.setattr(settings, "email_use_starttls", False)
    monkeypatch.setattr(settings, "email_smtp_port", 465)

    smtp, smtp_context = make_smtp_mock()
    mock_smtp_ssl.return_value = smtp_context

    send_verification_email(
        "user@example.com",
        "Jackson",
        "123456",
    )

    mock_smtp_ssl.assert_called_once()
    smtp.login.assert_called_once_with(
        "test@gmail.com",
        "test-app-password",
    )
    smtp.send_message.assert_called_once()
