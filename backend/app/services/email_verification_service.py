import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from math import ceil

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.email_verification import EmailVerification
from app.models.user import User


class EmailVerificationError(Exception):
    """Base exception for email verification operations."""


class EmailVerificationCooldownError(EmailVerificationError):
    """Raised when a verification code is requested too soon."""

    def __init__(self, retry_after_seconds: int):
        self.retry_after_seconds = retry_after_seconds
        super().__init__(
            f"Please wait {retry_after_seconds} seconds before requesting another code."
        )


def _get_hmac_key() -> bytes:
    secret = settings.secret_key

    if hasattr(secret, "get_secret_value"):
        secret = secret.get_secret_value()

    if not secret:
        raise RuntimeError("Application secret key is not configured.")

    return str(secret).encode("utf-8")


def _hash_verification_code(user_id, code: str) -> str:
    message = f"{user_id}:{code}".encode("utf-8")

    return hmac.new(
        _get_hmac_key(),
        message,
        hashlib.sha256,
    ).hexdigest()


def generate_verification_code() -> str:
    """Generate a cryptographically secure six-digit OTP."""
    return f"{secrets.randbelow(1_000_000):06d}"


def issue_email_verification(
    db: Session,
    user: User,
    now: datetime | None = None,
) -> str:
    """
    Create or replace a user's verification code.

    The caller owns the transaction and must commit after successfully
    issuing the code. The plaintext code is returned only so the caller
    can deliver it by email.
    """
    now = now or datetime.now(timezone.utc)

    verification = db.scalar(
        select(EmailVerification)
        .where(EmailVerification.user_id == user.id)
        .with_for_update()
    )

    cooldown_seconds = (
        settings.email_verification_resend_cooldown_seconds
    )

    if verification is not None:
        cooldown_until = verification.last_sent_at + timedelta(
            seconds=cooldown_seconds
        )

        if now < cooldown_until:
            retry_after = max(
                1,
                ceil((cooldown_until - now).total_seconds()),
            )
            raise EmailVerificationCooldownError(retry_after)

    code = generate_verification_code()

    code_hash = _hash_verification_code(user.id, code)

    expires_at = now + timedelta(
        minutes=settings.email_verification_code_expire_minutes
    )

    if verification is None:
        verification = EmailVerification(
            user_id=user.id,
            code_hash=code_hash,
            attempts=0,
            expires_at=expires_at,
            last_sent_at=now,
        )
        db.add(verification)
    else:
        verification.code_hash = code_hash
        verification.attempts = 0
        verification.expires_at = expires_at
        verification.last_sent_at = now
        verification.consumed_at = None

    db.flush()

    return code


def verify_email_code(
    db: Session,
    user: User,
    code: str,
    now: datetime | None = None,
) -> bool:
    """
    Verify a user's OTP.

    Returns True when verification succeeds and False when the code is
    missing, invalid, expired, already consumed, or attempts are exhausted.

    The caller owns the transaction and must commit the result, including
    failed attempts, so attempt limits cannot be bypassed by rollback.
    """
    now = now or datetime.now(timezone.utc)

    verification = db.scalar(
        select(EmailVerification)
        .where(EmailVerification.user_id == user.id)
        .with_for_update()
    )

    if verification is None:
        return False

    if verification.consumed_at is not None:
        return False

    max_attempts = settings.email_verification_max_attempts

    if verification.attempts >= max_attempts:
        return False

    if now >= verification.expires_at:
        verification.consumed_at = now
        db.flush()
        return False

    valid_format = (
        isinstance(code, str)
        and len(code) == 6
        and code.isascii()
        and code.isdigit()
    )

    supplied_hash = _hash_verification_code(
        user.id,
        code if isinstance(code, str) else "",
    )

    code_matches = (
        valid_format
        and hmac.compare_digest(
            supplied_hash,
            verification.code_hash,
        )
    )

    if not code_matches:
        verification.attempts += 1
        db.flush()
        return False

    verification.consumed_at = now
    user.email_verified_at = now

    db.flush()

    return True
