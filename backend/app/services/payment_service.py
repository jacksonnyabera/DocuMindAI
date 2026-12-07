
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payment import Payment
from app.models.subscription_plan import SubscriptionPlan
from app.models.user import User


class PaymentAuthorizationError(Exception):
    """Raised when a user is not authorized to initiate a payment."""


class PaymentPlanUnavailableError(Exception):
    """Raised when the requested subscription plan is unavailable."""


class PaymentConfigurationError(Exception):
    """Raised when a plan has no valid paid billing configuration."""


class PaymentIdempotencyConflictError(Exception):
    """Raised when an idempotency key is reused for another payment intent."""


def create_pending_payment(
    db: Session,
    *,
    current_user: User,
    plan_id: UUID,
    billing_interval: str,
    idempotency_key: str,
) -> Payment:
    """
    Create a pending subscription payment.

    The amount and currency are always determined from the database.
    No payment provider request is made here.
    """

    if current_user.role != "owner":
        raise PaymentAuthorizationError(
            "Only organization owners can initiate payments."
        )

    if billing_interval not in {"monthly", "annual"}:
        raise PaymentConfigurationError("Invalid billing interval.")

    normalized_key = idempotency_key.strip()

    if not normalized_key or len(normalized_key) > 100:
        raise PaymentConfigurationError(
            "A valid idempotency key is required."
        )

    existing_payment = db.scalar(
        select(Payment).where(
            Payment.organization_id == current_user.organization_id,
            Payment.idempotency_key == normalized_key,
        )
    )

    if existing_payment is not None:
        same_intent = (
            existing_payment.plan_id == plan_id
            and existing_payment.billing_interval == billing_interval
            and existing_payment.provider == "mpesa"
        )

        if not same_intent:
            raise PaymentIdempotencyConflictError(
                "This idempotency key has already been used for another payment."
            )

        return existing_payment

    plan = db.scalar(
        select(SubscriptionPlan).where(
            SubscriptionPlan.id == plan_id,
            SubscriptionPlan.is_active.is_(True),
        )
    )

    if plan is None:
        raise PaymentPlanUnavailableError(
            "The requested subscription plan is unavailable."
        )

    if billing_interval == "monthly":
        amount = plan.monthly_price_amount
    else:
        amount = plan.annual_price_amount

    if amount is None or amount <= 0:
        raise PaymentConfigurationError(
            "This plan does not have a valid paid price for the selected interval."
        )

    payment = Payment(
        organization_id=current_user.organization_id,
        plan_id=plan.id,
        provider="mpesa",
        status="pending",
        billing_interval=billing_interval,
        currency=plan.currency,
        amount=amount,
        idempotency_key=normalized_key,
    )

    db.add(payment)
    db.flush()

    return payment
