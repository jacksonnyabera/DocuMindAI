from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.mpesa_transaction_status_check import (
    MpesaTransactionStatusCheck,
)
from app.models.payment import Payment
from app.services.mpesa_transaction_status import (
    MpesaTransactionStatusClient,
)


class MpesaTransactionStatusServiceError(Exception):
    """Base exception for transaction status workflow errors."""


class MpesaTransactionStatusPaymentNotFoundError(
    MpesaTransactionStatusServiceError
):
    """The requested payment does not exist."""


class MpesaTransactionStatusPaymentNotEligibleError(
    MpesaTransactionStatusServiceError
):
    """The payment is not eligible for independent verification."""


class MpesaTransactionStatusAlreadyPendingError(
    MpesaTransactionStatusServiceError
):
    """A transaction status request is already awaiting its callback."""


def request_mpesa_transaction_status(
    db: Session,
    payment_id: UUID,
    client: MpesaTransactionStatusClient,
) -> MpesaTransactionStatusCheck:
    """Request independent verification and persist Daraja's acknowledgement.

    An accepted request is not proof of payment. The resulting callback
    must be independently validated before any payment reconciliation.
    """

    payment = db.scalar(
        select(Payment).where(Payment.id == payment_id)
    )

    if payment is None:
        raise MpesaTransactionStatusPaymentNotFoundError(
            "Payment was not found."
        )

    if (
        payment.provider != "mpesa"
        or payment.status != "pending"
        or payment.currency != "KES"
        or payment.provider_result_code != 0
        or payment.callback_received_at is None
        or not payment.provider_receipt_number
    ):
        raise MpesaTransactionStatusPaymentNotEligibleError(
            "Payment must have a successful STK callback and receipt "
            "before independent verification."
        )

    existing_check = db.scalar(
        select(MpesaTransactionStatusCheck).where(
            MpesaTransactionStatusCheck.payment_id == payment.id,
            MpesaTransactionStatusCheck.status == "pending",
        )
    )

    if existing_check is not None:
        raise MpesaTransactionStatusAlreadyPendingError(
            "A transaction status request is already awaiting its callback."
        )

    result = client.query_transaction_status(
        transaction_id=payment.provider_receipt_number,
    )

    if not result.is_accepted:
        raise MpesaTransactionStatusServiceError(
            "Daraja did not accept the transaction status request."
        )

    status_check = MpesaTransactionStatusCheck(
        payment_id=payment.id,
        transaction_id=payment.provider_receipt_number,
        originator_conversation_id=result.originator_conversation_id,
        conversation_id=result.conversation_id,
        status="pending",
    )

    try:
        db.add(status_check)
        db.commit()
        db.refresh(status_check)
    except Exception:
        db.rollback()
        raise

    return status_check
