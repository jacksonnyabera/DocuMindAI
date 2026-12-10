from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.payment import Payment
from app.models.user import User
from app.services.mpesa_oauth import MpesaOAuthError
from app.services.mpesa_stk import MpesaSTKClient, MpesaSTKError
from app.services.payment_service import (
    create_pending_payment,
)


class MpesaPaymentInitiationError(Exception):
    """Raised when the STK Push outcome cannot be confirmed."""


class MpesaPaymentAlreadyInProgressError(Exception):
    """Raised when the same payment intent is already being processed."""


def initiate_mpesa_payment(
    db: Session,
    *,
    current_user: User,
    plan_id: UUID,
    billing_interval: str,
    idempotency_key: str,
    phone_number: str,
    stk_client: MpesaSTKClient,
) -> Payment:
    """
    Create a pending payment and initiate its STK Push.

    The payment is committed before contacting Daraja so that an accepted
    provider request is not lost if the application stops unexpectedly.

    Repeated requests with the same idempotency key never send another
    STK Push when the original request may already have been submitted.
    """

    normalized_key = idempotency_key.strip()

    existing_payment = db.scalar(
        select(Payment).where(
            Payment.organization_id == current_user.organization_id,
            Payment.idempotency_key == normalized_key,
        )
    )

    try:
        payment = create_pending_payment(
            db,
            current_user=current_user,
            plan_id=plan_id,
            billing_interval=billing_interval,
            idempotency_key=normalized_key,
        )
    except Exception:
        db.rollback()
        raise

    if existing_payment is not None:
        if existing_payment.checkout_request_id:
            return existing_payment

        raise MpesaPaymentAlreadyInProgressError(
            "This payment has already been submitted or is being processed. "
            "Do not retry it with the same idempotency key."
        )

    try:
        # Persist the payment before making the external provider request.
        db.commit()
    except IntegrityError:
        db.rollback()

        concurrent_payment = db.scalar(
            select(Payment).where(
                Payment.organization_id == current_user.organization_id,
                Payment.idempotency_key == normalized_key,
            )
        )

        if concurrent_payment is not None:
            if concurrent_payment.checkout_request_id:
                return concurrent_payment

            raise MpesaPaymentAlreadyInProgressError(
                "This payment is already being processed."
            )

        raise

    try:
        result = stk_client.initiate_stk_push(
            phone_number=phone_number,
            amount=payment.amount // 100,
            account_reference=f"DM{payment.id.hex[:10].upper()}",
            transaction_description="Subscription",
        )
    except (MpesaSTKError, MpesaOAuthError) as exc:
        # A timeout or connection failure may occur after Daraja receives
        # the request. Keep the payment pending and prevent blind retries.
        payment.failure_reason = (
            "STK Push outcome could not be confirmed. "
            "Reconcile this payment before attempting another request."
        )
        db.add(payment)
        db.commit()

        raise MpesaPaymentInitiationError(
            "The M-Pesa request could not be confirmed. "
            "Check the payment status before trying again."
        ) from exc

    payment.checkout_request_id = result.checkout_request_id
    payment.merchant_request_id = result.merchant_request_id
    payment.failure_reason = None

    db.add(payment)
    db.commit()
    db.refresh(payment)

    return payment