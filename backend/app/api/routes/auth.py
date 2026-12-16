import calendar
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.core.tokens import create_access_token
from app.db.session import get_db
from app.models.organization import Organization
from app.models.organization_storage import OrganizationStorage
from app.models.organization_usage import OrganizationUsage
from app.models.subscription import Subscription
from app.models.subscription_plan import SubscriptionPlan
from app.models.user import User
from app.schemas.auth import (
    RegisterRequest,
    RegistrationPendingResponse,
    ResendVerificationRequest,
    TokenResponse,
    VerificationResponse,
    VerifyEmailRequest,
)
from app.services.email_service import (
    EmailDeliveryError,
    send_verification_email,
)
from app.services.email_verification_service import (
    EmailVerificationCooldownError,
    issue_email_verification,
    verify_email_code,
)


router = APIRouter(prefix="/auth", tags=["Authentication"])


def create_token_response(user: User) -> dict:
    token = create_access_token(
        user_id=user.id,
        organization_id=user.organization_id,
    )

    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": settings.access_token_expire_minutes * 60,
        "user_id": str(user.id),
        "organization_id": str(user.organization_id),
        "full_name": user.full_name,
        "email": user.email,
        "role": user.role,
    }


def add_calendar_month(value: datetime) -> datetime:
    """Add one calendar month, clamping to the last valid day."""
    month = value.month % 12 + 1
    year = value.year + (value.month // 12)
    day = min(value.day, calendar.monthrange(year, month)[1])

    return value.replace(year=year, month=month, day=day)


def require_authentication_configuration() -> None:
    secret = settings.secret_key
    if hasattr(secret, "get_secret_value"):
        secret = secret.get_secret_value()

    if not secret:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Authentication is not configured.",
        )


def get_user_by_email(db: Session, email: str):
    return (
        db.query(User)
        .filter(func.lower(User.email) == email.strip().lower())
        .first()
    )


@router.post(
    "/register",
    response_model=RegistrationPendingResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    payload: RegisterRequest,
    db: Session = Depends(get_db),
):
    """Create an organization and owner, then send an email verification code."""
    require_authentication_configuration()

    if not settings.email_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email verification is temporarily unavailable.",
        )

    if get_user_by_email(db, payload.email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    try:
        free_plan = (
            db.query(SubscriptionPlan)
            .filter(
                SubscriptionPlan.slug == "free",
                SubscriptionPlan.is_active.is_(True),
            )
            .first()
        )

        if free_plan is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Registration is temporarily unavailable.",
            )

        now = datetime.now(timezone.utc)
        period_end = add_calendar_month(now)

        organization = Organization(name=payload.organization_name)
        db.add(organization)
        db.flush()

        user = User(
            organization_id=organization.id,
            email=payload.email,
            full_name=payload.full_name,
            password_hash=hash_password(payload.password),
            role="owner",
        )
        db.add(user)
        db.flush()

        subscription = Subscription(
            organization_id=organization.id,
            plan_id=free_plan.id,
            status="active",
            billing_interval="monthly",
            currency=free_plan.currency,
            price_amount=free_plan.monthly_price_amount,
            current_period_start=now,
            current_period_end=period_end,
        )

        usage = OrganizationUsage(
            organization_id=organization.id,
            period_start=now.date(),
            period_end=period_end.date(),
        )

        storage = OrganizationStorage(
            organization_id=organization.id,
            used_bytes=0,
        )

        db.add_all([subscription, usage, storage])

        verification_code = issue_email_verification(db, user)
        db.commit()

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    try:
        send_verification_email(
            recipient_email=user.email,
            recipient_name=user.full_name,
            verification_code=verification_code,
        )
    except EmailDeliveryError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Your account was created, but the verification email "
                "could not be sent. Please request another code."
            ),
        )

    return {
        "message": "Account created. Check your email for the six-digit verification code.",
        "email": user.email,
        "organization_id": str(user.organization_id),
        "verification_required": True,
    }


@router.post(
    "/verify-email",
    response_model=VerificationResponse,
)
def verify_email(
    payload: VerifyEmailRequest,
    db: Session = Depends(get_db),
):
    """Verify an account using its six-digit email code."""
    user = get_user_by_email(db, payload.email)

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification code.",
        )

    if user.email_verified_at is not None:
        return {"message": "Email address is already verified."}

    try:
        verified = verify_email_code(
            db=db,
            user=user,
            code=payload.code,
        )
        # Commit even when the code is wrong so failed attempts are counted.
        db.commit()
    except Exception:
        db.rollback()
        raise

    if not verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification code.",
        )

    return {"message": "Email address verified successfully. You can now log in."}


@router.post(
    "/resend-verification",
    response_model=VerificationResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def resend_verification(
    payload: ResendVerificationRequest,
    db: Session = Depends(get_db),
):
    """Resend a verification code, subject to the configured cooldown."""
    if not settings.email_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email verification is temporarily unavailable.",
        )

    user = get_user_by_email(db, payload.email)

    # Keep the response generic to avoid revealing whether an email is registered.
    if user is None or user.email_verified_at is not None:
        return {
            "message": "If the account requires verification, a code will be sent.",
        }

    try:
        verification_code = issue_email_verification(db, user)
        db.commit()
    except EmailVerificationCooldownError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        )
    except Exception:
        db.rollback()
        raise

    try:
        send_verification_email(
            recipient_email=user.email,
            recipient_name=user.full_name,
            verification_code=verification_code,
        )
    except EmailDeliveryError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The verification email could not be sent. Please try again later.",
        )

    return {
        "message": "If the account requires verification, a code will be sent.",
    }


@router.post(
    "/login",
    response_model=TokenResponse,
)
def login(
    credentials: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    """Authenticate a verified user and return an access token."""
    require_authentication_configuration()

    email = credentials.username.strip().lower()
    user = get_user_by_email(db, email)

    if user is None or not verify_password(
        credentials.password,
        user.password_hash,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if user.email_verified_at is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email address before logging in.",
        )

    return create_token_response(user)
