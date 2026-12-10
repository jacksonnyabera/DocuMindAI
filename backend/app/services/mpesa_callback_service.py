from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payment import Payment
from app.schemas.mpesa_callback import MpesaSTKCallback


class MpesaCallbackError(Exception):
    """Base exception for callback processing errors."""


class MpesaCallbackPaymentNotFoundError(MpesaCallbackError):
    """No payment matches the supplied checkout request ID."""


class MpesaCallbackMismatchError(MpesaCallbackError):
    """Callback identifiers or payment details do not match."""


class MpesaCallbackConflictError(MpesaCallbackError):
    """A conflicting callback was already recorded."""


def _get_single_metadata_value(
    callback: MpesaSTKCallback,
    name: str,
):
    metadata = callback.callback_metadata

    if metadata is None:
        raise MpesaCallbackMismatchError(
            f"Successful callback is missing {name} metadata."
        )

    values = metadata.values_for(name)

    if len(values) != 1:
        raise MpesaCallbackMismatchError(
            f"Successful callback must contain exactly one {name} value."
        )

    return values[0]


def _validate_success_metadata(
    callback: MpesaSTKCallback,
    payment: Payment,
) -> str:
    amount = _get_single_metadata_value(callback, "Amount")
    receipt = _get_single_metadata_value(
        callback,
        "MpesaReceiptNumber",
    )

    # Daraja reports whole KES. The database stores minor units.
    if isinstance(amount, bool) or not isinstance(amount, int):
        raise MpesaCallbackMismatchError(
            "Callback amount must be a whole-number KES value."
        )

    if payment.amount % 100 != 0:
        raise MpesaCallbackMismatchError(
            "Stored payment amount is not a whole KES amount."
        )

    if amount != payment.amount // 100:
        raise MpesaCallbackMismatchError(
            "Callback amount does not match the payment amount."
        )

    if not isinstance(receipt, str):
        raise MpesaCallbackMismatchError(
            "Callback receipt number is invalid."
        )

    receipt = receipt.strip()

    if not receipt or len(receipt) > 30:
        raise MpesaCallbackMismatchError(
            "Callback receipt number is invalid."
        )

    return receipt


def process_mpesa_callback(
    db: Session,
    callback: MpesaSTKCallback,
) -> Payment:
    """
    Validate and persist an STK callback as unverified provider evidence.

    This function deliberately does not complete payments or activate
    subscriptions. Independent provider transaction verification is required.
    """

    payment = db.scalar(
        select(Payment)
        .where(
            Payment.provider == "mpesa",
            Payment.checkout_request_id
            == callback.checkout_request_id,
        )
        .with_for_update()
    )

    if payment is None:
        raise MpesaCallbackPaymentNotFoundError(
            "No payment matches this checkout request."
        )

    if payment.merchant_request_id != callback.merchant_request_id:
        raise MpesaCallbackMismatchError(
            "Merchant request ID does not match the payment."
        )

    receipt_number = None

    if callback.result_code == 0:
        receipt_number = _validate_success_metadata(
            callback,
            payment,
        )

    # An identical callback is safe to acknowledge without rewriting it.
    if payment.callback_received_at is not None:
        is_duplicate = (
            payment.provider_result_code == callback.result_code
            and payment.provider_result_description
            == callback.result_description
            and payment.provider_receipt_number == receipt_number
        )

        if is_duplicate:
            return payment

        raise MpesaCallbackConflictError(
            "A different callback has already been recorded for this payment."
        )

    if (
        payment.provider_result_code is not None
        or payment.provider_result_description is not None
        or payment.provider_receipt_number is not None
    ):
        raise MpesaCallbackConflictError(
            "Payment contains incomplete callback data."
        )

    payment.provider_result_code = callback.result_code
    payment.provider_result_description = callback.result_description
    payment.provider_receipt_number = receipt_number
    payment.callback_received_at = datetime.now(timezone.utc)

    db.add(payment)
    db.commit()
    db.refresh(payment)

    return payment
