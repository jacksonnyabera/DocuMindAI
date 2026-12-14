import calendar
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.invoice import Invoice
from app.models.organization import Organization
from app.models.payment import Payment
from app.models.subscription import Subscription
from app.models.subscription_plan import SubscriptionPlan
from app.models.mpesa_transaction_status_check import (
    MpesaTransactionStatusCheck,
)


class MpesaPaymentReconciliationError(Exception):
    """Base error for verified payment reconciliation."""


class MpesaPaymentReconciliationConflictError(
    MpesaPaymentReconciliationError
):
    """Payment cannot safely be reconciled."""


class MpesaPaymentNotVerifiedError(
    MpesaPaymentReconciliationError
):
    """Independent Daraja verification is not successful."""


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def _add_billing_interval(
    start: datetime,
    interval: str,
) -> datetime:
    """Add one calendar month or year without fixed-day estimates."""

    months = {
        "monthly": 1,
        "annual": 12,
    }.get(interval)

    if months is None:
        raise MpesaPaymentReconciliationConflictError(
            "Unsupported billing interval."
        )

    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1

    day = min(
        start.day,
        calendar.monthrange(year, month)[1],
    )

    return start.replace(
        year=year,
        month=month,
        day=day,
    )


def _create_invoice(
    db: Session,
    *,
    payment: Payment,
    plan: SubscriptionPlan,
    subscription: Subscription,
) -> Invoice:
    """Create one immutable invoice for a reconciled payment."""

    existing_invoice = db.scalar(
        select(Invoice).where(
            Invoice.payment_id == payment.id
        )
    )

    if existing_invoice is not None:
        return existing_invoice

    if not payment.provider_receipt_number:
        raise MpesaPaymentReconciliationConflictError(
            "Completed payment has no M-Pesa receipt number."
        )

    invoice = Invoice(
        organization_id=payment.organization_id,
        payment_id=payment.id,
        invoice_number=f"INV-{payment.id.hex.upper()}",
        plan_name=plan.name,
        billing_interval=payment.billing_interval,
        currency=payment.currency,
        amount=payment.amount,
        billing_period_start=subscription.current_period_start,
        billing_period_end=subscription.current_period_end,
        payment_reference=payment.provider_receipt_number,
    )

    db.add(invoice)
    db.flush()

    return invoice


def reconcile_verified_mpesa_payment(
    db: Session,
    payment_id: UUID,
    *,
    now: datetime | None = None,
) -> Subscription:
    """Complete a verified M-Pesa payment and create its subscription.

    Existing subscriptions remain active until their period ends.
    A paid subscription is scheduled to begin at that boundary.

    Payment completion, subscription creation, and invoice creation
    share one database transaction.

    Repeated calls are idempotent.
    """

    now = _as_utc(now or datetime.now(timezone.utc))

    try:
        payment = db.scalar(
            select(Payment)
            .where(Payment.id == payment_id)
            .with_for_update()
        )

        if payment is None:
            raise MpesaPaymentReconciliationConflictError(
                "Payment was not found."
            )

        # Idempotent replay after successful reconciliation.
        if payment.status == "completed":
            if payment.subscription_id is None:
                raise MpesaPaymentReconciliationConflictError(
                    "Completed payment has no linked subscription."
                )

            subscription = db.get(
                Subscription,
                payment.subscription_id,
            )

            if subscription is None:
                raise MpesaPaymentReconciliationConflictError(
                    "Linked subscription was not found."
                )

            return subscription

        if payment.status != "pending":
            raise MpesaPaymentReconciliationConflictError(
                "Only pending payments can be reconciled."
            )

        if (
            payment.provider != "mpesa"
            or payment.currency != "KES"
            or payment.amount <= 0
            or payment.amount % 100 != 0
        ):
            raise MpesaPaymentReconciliationConflictError(
                "Payment details are not valid for M-Pesa reconciliation."
            )

        status_check = db.scalar(
            select(MpesaTransactionStatusCheck).where(
                MpesaTransactionStatusCheck.payment_id == payment.id,
                MpesaTransactionStatusCheck.status == "succeeded",
            )
        )

        if status_check is None:
            raise MpesaPaymentNotVerifiedError(
                "Daraja transaction verification has not succeeded."
            )

        if (
            status_check.callback_received_at is None
            or status_check.result_code != 0
            or status_check.returned_amount_kes != payment.amount // 100
            or status_check.returned_receipt_number
            != payment.provider_receipt_number
            or status_check.transaction_id
            != payment.provider_receipt_number
            or (status_check.transaction_status or "").casefold()
            != "completed"
        ):
            raise MpesaPaymentNotVerifiedError(
                "Daraja verification evidence does not match the payment."
            )

        organization = db.scalar(
            select(Organization)
            .where(Organization.id == payment.organization_id)
            .with_for_update()
        )

        if organization is None:
            raise MpesaPaymentReconciliationConflictError(
                "Payment organization was not found."
            )

        plan = db.get(SubscriptionPlan, payment.plan_id)

        if plan is None or plan.currency != payment.currency:
            raise MpesaPaymentReconciliationConflictError(
                "The purchased subscription plan is unavailable or "
                "has a different currency."
            )

        existing_scheduled = db.scalar(
            select(Subscription)
            .where(
                Subscription.organization_id == payment.organization_id,
                Subscription.status == "scheduled",
                Subscription.ended_at.is_(None),
            )
            .with_for_update()
        )

        if existing_scheduled is not None:
            raise MpesaPaymentReconciliationConflictError(
                "This organization already has a scheduled subscription."
            )

        current_subscription = db.scalar(
            select(Subscription)
            .where(
                Subscription.organization_id == payment.organization_id,
                Subscription.status.in_(
                    ["active", "trialing", "past_due"]
                ),
                Subscription.ended_at.is_(None),
            )
            .order_by(Subscription.current_period_end.desc())
            .with_for_update()
        )

        start_at = now

        if current_subscription is not None:
            current_end = _as_utc(
                current_subscription.current_period_end
            )

            if current_end > now:
                start_at = current_end
            else:
                current_subscription.status = "expired"
                current_subscription.ended_at = current_end
                db.flush()

        end_at = _add_billing_interval(
            start_at,
            payment.billing_interval,
        )

        subscription_status = (
            "scheduled" if start_at > now else "active"
        )

        subscription = Subscription(
            organization_id=payment.organization_id,
            plan_id=payment.plan_id,
            status=subscription_status,
            billing_interval=payment.billing_interval,
            currency=payment.currency,
            price_amount=payment.amount,
            current_period_start=start_at,
            current_period_end=end_at,
            started_at=start_at,
            cancel_at_period_end=False,
        )

        db.add(subscription)
        db.flush()

        payment.status = "completed"
        payment.subscription_id = subscription.id
        payment.provider_reference = (
            payment.provider_receipt_number
        )

        _create_invoice(
            db,
            payment=payment,
            plan=plan,
            subscription=subscription,
        )

        db.commit()
        db.refresh(subscription)

        return subscription

    except Exception:
        db.rollback()
        raise
