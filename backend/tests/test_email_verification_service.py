from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.email_verification import EmailVerification
from app.services import email_verification_service as verification_service


@pytest.fixture
def fixed_time():
    return datetime(2026, 12, 15, 9, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def fixed_code(monkeypatch):
    monkeypatch.setattr(
        verification_service,
        "generate_verification_code",
        lambda: "123456",
    )
    return "123456"


def test_generates_six_digit_verification_code():
    for _ in range(100):
        code = verification_service.generate_verification_code()
        assert len(code) == 6
        assert code.isascii()
        assert code.isdigit()


def test_issues_verification_code_and_stores_only_hash(
    db,
    user,
    fixed_time,
    fixed_code,
):
    code = verification_service.issue_email_verification(
        db,
        user,
        now=fixed_time,
    )

    verification = db.scalar(
        select(EmailVerification).where(
            EmailVerification.user_id == user.id
        )
    )

    assert code == fixed_code
    assert verification is not None
    assert verification.code_hash != fixed_code
    assert len(verification.code_hash) == 64
    assert verification.attempts == 0
    assert verification.expires_at == (
        fixed_time
        + timedelta(
            minutes=verification_service.settings
            .email_verification_code_expire_minutes
        )
    )
    assert verification.consumed_at is None


def test_valid_code_verifies_email(
    db,
    user,
    fixed_time,
    fixed_code,
):
    verification_service.issue_email_verification(
        db,
        user,
        now=fixed_time,
    )

    result = verification_service.verify_email_code(
        db,
        user,
        fixed_code,
        now=fixed_time + timedelta(seconds=10),
    )

    assert result is True
    assert user.email_verified_at is not None

    verification = db.scalar(
        select(EmailVerification).where(
            EmailVerification.user_id == user.id
        )
    )
    assert verification.consumed_at is not None


def test_invalid_code_increments_attempts(
    db,
    user,
    fixed_time,
    fixed_code,
):
    verification_service.issue_email_verification(
        db,
        user,
        now=fixed_time,
    )

    result = verification_service.verify_email_code(
        db,
        user,
        "999999",
        now=fixed_time + timedelta(seconds=5),
    )

    verification = db.scalar(
        select(EmailVerification).where(
            EmailVerification.user_id == user.id
        )
    )

    assert result is False
    assert verification.attempts == 1
    assert user.email_verified_at is None


def test_exhausted_attempts_reject_correct_code(
    db,
    user,
    fixed_time,
    fixed_code,
):
    verification_service.issue_email_verification(
        db,
        user,
        now=fixed_time,
    )

    max_attempts = (
        verification_service.settings.email_verification_max_attempts
    )

    for attempt in range(max_attempts):
        result = verification_service.verify_email_code(
            db,
            user,
            "999999",
            now=fixed_time + timedelta(seconds=attempt + 1),
        )
        assert result is False
        db.flush()

    result = verification_service.verify_email_code(
        db,
        user,
        fixed_code,
        now=fixed_time + timedelta(seconds=max_attempts + 1),
    )

    verification = db.scalar(
        select(EmailVerification).where(
            EmailVerification.user_id == user.id
        )
    )

    assert result is False
    assert verification.attempts == max_attempts
    assert user.email_verified_at is None


def test_expired_code_is_rejected(
    db,
    user,
    fixed_time,
    fixed_code,
):
    verification_service.issue_email_verification(
        db,
        user,
        now=fixed_time,
    )

    expiry_minutes = (
        verification_service.settings.email_verification_code_expire_minutes
    )

    result = verification_service.verify_email_code(
        db,
        user,
        fixed_code,
        now=fixed_time + timedelta(minutes=expiry_minutes + 1),
    )

    verification = db.scalar(
        select(EmailVerification).where(
            EmailVerification.user_id == user.id
        )
    )

    assert result is False
    assert verification.consumed_at is not None
    assert user.email_verified_at is None


def test_consumed_code_cannot_be_reused(
    db,
    user,
    fixed_time,
    fixed_code,
):
    verification_service.issue_email_verification(
        db,
        user,
        now=fixed_time,
    )

    first_result = verification_service.verify_email_code(
        db,
        user,
        fixed_code,
        now=fixed_time + timedelta(seconds=5),
    )

    second_result = verification_service.verify_email_code(
        db,
        user,
        fixed_code,
        now=fixed_time + timedelta(seconds=10),
    )

    assert first_result is True
    assert second_result is False


def test_resend_is_blocked_during_cooldown(
    db,
    user,
    fixed_time,
    fixed_code,
):
    verification_service.issue_email_verification(
        db,
        user,
        now=fixed_time,
    )

    cooldown = (
        verification_service.settings
        .email_verification_resend_cooldown_seconds
    )

    with pytest.raises(
        verification_service.EmailVerificationCooldownError
    ):
        verification_service.issue_email_verification(
            db,
            user,
            now=fixed_time + timedelta(seconds=cooldown - 1),
        )


def test_resend_succeeds_after_cooldown_and_replaces_code(
    db,
    user,
    fixed_time,
    monkeypatch,
):
    monkeypatch.setattr(
        verification_service,
        "generate_verification_code",
        lambda: "123456",
    )

    first_code = verification_service.issue_email_verification(
        db,
        user,
        now=fixed_time,
    )

    cooldown = (
        verification_service.settings
        .email_verification_resend_cooldown_seconds
    )

    monkeypatch.setattr(
        verification_service,
        "generate_verification_code",
        lambda: "654321",
    )

    second_code = verification_service.issue_email_verification(
        db,
        user,
        now=fixed_time + timedelta(seconds=cooldown),
    )

    verification = db.scalar(
        select(EmailVerification).where(
            EmailVerification.user_id == user.id
        )
    )

    assert first_code == "123456"
    assert second_code == "654321"
    assert verification.code_hash == (
        verification_service._hash_verification_code(
            user.id,
            "654321",
        )
    )
    assert verification.attempts == 0
    assert verification.consumed_at is None


def test_verification_without_issued_code_returns_false(
    db,
    user,
    fixed_time,
):
    result = verification_service.verify_email_code(
        db,
        user,
        "123456",
        now=fixed_time,
    )

    assert result is False
    assert user.email_verified_at is None


@pytest.mark.parametrize(
    "invalid_code",
    [
        "",
        "12345",
        "1234567",
        "abcdef",
        "１２３４５６",
    ],
)
def test_malformed_code_is_rejected(
    db,
    user,
    fixed_time,
    fixed_code,
    invalid_code,
):
    verification_service.issue_email_verification(
        db,
        user,
        now=fixed_time,
    )

    result = verification_service.verify_email_code(
        db,
        user,
        invalid_code,
        now=fixed_time + timedelta(seconds=5),
    )

    verification = db.scalar(
        select(EmailVerification).where(
            EmailVerification.user_id == user.id
        )
    )

    assert result is False
    assert verification.attempts == 1
