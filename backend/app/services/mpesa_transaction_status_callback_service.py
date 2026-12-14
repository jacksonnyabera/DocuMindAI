
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.mpesa_transaction_status_check import (
    MpesaTransactionStatusCheck,
)
from app.models.payment import Payment
from app.schemas.mpesa_callback import MpesaTransactionStatusResult


class MpesaTransactionStatusCallbackError(Exception):
    """Base exception for Transaction Status callback processing."""


class MpesaTransactionStatusCheckNotFoundError(
    MpesaTransactionStatusCallbackError
):
    """No stored request matches the callback conversation IDs."""


class MpesaTransactionStatusCallbackMismatchError(
    MpesaTransactionStatusCallbackError
):
    """Callback identifiers or transaction details do not match."""


class MpesaTransactionStatusCallbackConflictError(
    MpesaTransactionStatusCallbackError
):
    """A conflicting callback has already been recorded."""


def _single_result_value(
    callback: MpesaTransactionStatusResult,
    key: str,
):
    parameters = callback.result_parameters

    if parameters is None:
        raise MpesaTransactionStatusCallbackMismatchError(
            f"Successful callback is missing {key}."
        )

    values = parameters.values_for(key)

    if len(values) != 1:
        raise MpesaTransactionStatusCallbackMismatchError(
            f"Successful callback must contain exactly one {key} value."
        )

    return values[0]


def _validate_success_parameters(
    callback: MpesaTransactionStatusResult,
    payment: Payment,
) -> tuple[str, int, str]:
    amount = _single_result_value(callback, "Amount")
    receipt = _single_result_value(callback, "ReceiptNo")
    transaction_status = _single_result_value(
        callback,
        "TransactionStatus",
    )

    if isinstance(amount, bool) or not isinstance(amount, int):
        raise MpesaTransactionStatusCallbackMismatchError(
            "Transaction Status amount must be a whole-number KES value."
        )

    if payment.amount % 100 != 0:
        raise MpesaTransactionStatusCallbackMismatchError(
            "Stored payment amount is not a whole KES amount."
        )

    if amount != payment.amount // 100:
        raise MpesaTransactionStatusCallbackMismatchError(
            "Transaction Status amount does not match the payment."
        )

    if not isinstance(receipt, str):
        raise MpesaTransactionStatusCallbackMismatchError(
            "Transaction Status receipt is invalid."
        )

    receipt = receipt.strip()

    if (
        not receipt
        or len(receipt) > 30
        or receipt != callback.transaction_id
        or receipt != payment.provider_receipt_number
    ):
        raise MpesaTransactionStatusCallbackMismatchError(
            "Transaction Status receipt does not match the payment."
        )

    if not isinstance(transaction_status, str):
        raise MpesaTransactionStatusCallbackMismatchError(
            "Transaction Status result is invalid."
        )

    transaction_status = transaction_status.strip()

    if not transaction_status or len(transaction_status) > 100:
        raise MpesaTransactionStatusCallbackMismatchError(
            "Transaction Status result is invalid."
        )

    if transaction_status.casefold() != "completed":
        raise MpesaTransactionStatusCallbackMismatchError(
            "Provider did not confirm a completed transaction."
        )

    return receipt, amount, transaction_status


def process_mpesa_transaction_status_callback(
    db: Session,
    callback: MpesaTransactionStatusResult,
) -> MpesaTransactionStatusCheck:
    """Validate and persist independent Daraja transaction-status evidence.

    This function records verification evidence only. Payment completion and
    subscription reconciliation are handled by the reconciliation service.
    """

    status_check = db.scalar(
        select(MpesaTransactionStatusCheck)
        .where(
            MpesaTransactionStatusCheck.originator_conversation_id
            == callback.originator_conversation_id,
            MpesaTransactionStatusCheck.conversation_id
            == callback.conversation_id,
        )
        .with_for_update()
    )

    if status_check is None:
        raise MpesaTransactionStatusCheckNotFoundError(
            "No transaction status request matches these conversation IDs."
        )

    if (
        status_check.originator_conversation_id
        != callback.originator_conversation_id
        or status_check.conversation_id != callback.conversation_id
    ):
        raise MpesaTransactionStatusCheckNotFoundError(
            "Transaction Status conversation IDs do not match."
        )

    if status_check.transaction_id != callback.transaction_id:
        raise MpesaTransactionStatusCallbackMismatchError(
            "Transaction ID does not match the stored status request."
        )

    payment = db.scalar(
        select(Payment)
        .where(Payment.id == status_check.payment_id)
        .with_for_update()
    )

    if payment is None:
        raise MpesaTransactionStatusCallbackMismatchError(
            "The payment associated with this status request no longer exists."
        )

    # Validate the original STK evidence independently of the payment's
    # current lifecycle status. Reconciliation may already have completed it.
    if (
        payment.provider != "mpesa"
        or payment.provider_result_code != 0
        or payment.callback_received_at is None
        or payment.provider_receipt_number != callback.transaction_id
    ):
        raise MpesaTransactionStatusCallbackMismatchError(
            "Payment does not match the original successful STK callback."
        )

    returned_receipt = None
    returned_amount = None
    transaction_status = None
    new_status = "failed"

    if callback.result_code == 0:
        (
            returned_receipt,
            returned_amount,
            transaction_status,
        ) = _validate_success_parameters(callback, payment)

        new_status = "succeeded"

    # Check for a duplicate BEFORE checking whether the payment is pending.
    # A successful reconciliation changes the payment to completed, but
    # that must not make a legitimate callback replay look invalid.
    if status_check.callback_received_at is not None:
        is_duplicate = (
            status_check.result_code == callback.result_code
            and status_check.result_description
            == callback.result_description
            and status_check.returned_receipt_number
            == returned_receipt
            and status_check.returned_amount_kes
            == returned_amount
            and status_check.transaction_status
            == transaction_status
            and status_check.status == new_status
        )

        if is_duplicate:
            if (
                payment.status == "completed"
                and payment.subscription_id is None
            ):
                raise MpesaTransactionStatusCallbackMismatchError(
                    "Completed payment is missing its subscription."
                )

            if payment.status not in {"pending", "completed"}:
                raise MpesaTransactionStatusCallbackMismatchError(
                    "Payment is not eligible for callback verification."
                )

            return status_check

        raise MpesaTransactionStatusCallbackConflictError(
            "A different Transaction Status callback was already recorded."
        )

    # A new callback must only verify a payment that is still pending.
    if payment.status != "pending":
        raise MpesaTransactionStatusCallbackMismatchError(
            "Payment is not pending transaction verification."
        )

    if (
        status_check.result_code is not None
        or status_check.result_description is not None
        or status_check.returned_receipt_number is not None
        or status_check.returned_amount_kes is not None
        or status_check.transaction_status is not None
    ):
        raise MpesaTransactionStatusCallbackConflictError(
            "Status check contains incomplete callback data."
        )

    status_check.result_code = callback.result_code
    status_check.result_description = callback.result_description
    status_check.returned_receipt_number = returned_receipt
    status_check.returned_amount_kes = returned_amount
    status_check.transaction_status = transaction_status
    status_check.status = new_status
    status_check.callback_received_at = datetime.now(timezone.utc)

    try:
        db.add(status_check)
        db.commit()
        db.refresh(status_check)
    except Exception:
        db.rollback()
        raise

    return status_check
