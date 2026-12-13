from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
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
    """An active transaction status request already exists."""


def request_mpesa_transaction_status(
    db: Session,
    payment_id: UUID,
    client: MpesaTransactionStatusClient,
) -> MpesaTransactionStatusCheck:
    """Reserve, submit, and persist an independent Daraja status request.

    A reservation is committed before the network call. If the network
    outcome is uncertain, the reservation remains active to prevent
    accidental duplicate requests.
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

    reservation = MpesaTransactionStatusCheck(
        payment_id=payment.id,
        transaction_id=payment.provider_receipt_number,
        status="requesting",
    )

    # The database's partial unique index is the concurrency safeguard.
    try:
        db.add(reservation)
        db.commit()
        db.refresh(reservation)
    except IntegrityError as exc:
        db.rollback()

        existing = db.scalar(
            select(MpesaTransactionStatusCheck).where(
                MpesaTransactionStatusCheck.payment_id == payment.id,
                MpesaTransactionStatusCheck.status.in_(
                    ("requesting", "pending")
                ),
            )
        )

        if existing is not None:
            raise MpesaTransactionStatusAlreadyPendingError(
                "A transaction status request is already active."
            ) from exc

        raise
    except Exception:
        db.rollback()
        raise

    # Do not delete or release the reservation on an uncertain network
    # failure. Daraja may have accepted the request despite a timeout.
    result = client.query_transaction_status(
        transaction_id=payment.provider_receipt_number,
    )

    if not result.is_accepted:
        reservation.status = "rejected"
        try:
            db.commit()
            db.refresh(reservation)
        except Exception:
            db.rollback()
            raise

        raise MpesaTransactionStatusServiceError(
            "Daraja did not accept the transaction status request."
        )

    reservation.originator_conversation_id = (
        result.originator_conversation_id
    )
    reservation.conversation_id = result.conversation_id
    reservation.status = "pending"

    try:
        db.commit()
        db.refresh(reservation)
    except Exception:
        db.rollback()
        raise

    return reservation
