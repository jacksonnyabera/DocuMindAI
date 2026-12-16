import html
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from app.core.config import settings


class EmailDeliveryError(Exception):
    """Raised when an application email cannot be delivered."""


def send_verification_email(
    recipient_email: str,
    recipient_name: str,
    verification_code: str,
) -> None:
    """Send a six-digit email verification code using configured SMTP."""

    if not settings.email_enabled:
        raise EmailDeliveryError("Email delivery is disabled.")

    if not recipient_email or "\n" in recipient_email or "\r" in recipient_email:
        raise ValueError("A valid recipient email address is required.")

    if not re.fullmatch(r"\d{6}", verification_code):
        raise ValueError("Verification code must contain exactly six digits.")

    safe_name = html.escape(recipient_name.strip() or "there")

    message = EmailMessage()
    message["Subject"] = "Verify your DocuMind AI email address"
    message["From"] = formataddr(
        (settings.email_from_name, settings.email_from)
    )
    message["To"] = recipient_email

    message.set_content(
        f"""Hello {recipient_name.strip() or "there"},

Your DocuMind AI email verification code is:

{verification_code}

This code expires in
{settings.email_verification_code_expire_minutes} minutes.

If you did not create a DocuMind AI account, you can ignore this email.

DocuMind AI
"""
    )

    message.add_alternative(
        f"""\
<html>
  <body>
    <p>Hello {safe_name},</p>
    <p>Your DocuMind AI email verification code is:</p>
    <h2 style="letter-spacing: 6px;">{verification_code}</h2>
    <p>
      This code expires in
      {settings.email_verification_code_expire_minutes} minutes.
    </p>
    <p>
      If you did not create a DocuMind AI account,
      you can ignore this email.
    </p>
    <p>DocuMind AI</p>
  </body>
</html>
""",
        subtype="html",
    )

    tls_context = ssl.create_default_context()

    try:
        if settings.email_use_starttls:
            with smtplib.SMTP(
                settings.email_smtp_host,
                settings.email_smtp_port,
                timeout=settings.email_smtp_timeout,
            ) as smtp:
                smtp.ehlo()
                smtp.starttls(context=tls_context)
                smtp.ehlo()
                smtp.login(
                    settings.email_smtp_username,
                    settings.email_smtp_password.get_secret_value(),
                )
                refused = smtp.send_message(message)
        else:
            with smtplib.SMTP_SSL(
                settings.email_smtp_host,
                settings.email_smtp_port,
                timeout=settings.email_smtp_timeout,
                context=tls_context,
            ) as smtp:
                smtp.login(
                    settings.email_smtp_username,
                    settings.email_smtp_password.get_secret_value(),
                )
                refused = smtp.send_message(message)

        if refused:
            raise EmailDeliveryError(
                "The SMTP server rejected the verification email recipient."
            )

    except EmailDeliveryError:
        raise
    except (OSError, smtplib.SMTPException) as exc:
        raise EmailDeliveryError(
            "Unable to send the verification email."
        ) from exc
