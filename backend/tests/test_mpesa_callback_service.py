
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.schemas.mpesa_callback import (
    MpesaCallbackMetadata,
    MpesaCallbackMetadataItem,
    MpesaSTKCallback,
)
from app.services.mpesa_callback_service import (
    MpesaCallbackConflictError,
    MpesaCallbackMismatchError,
    MpesaCallbackPaymentNotFoundError,
    process_mpesa_callback,
)


@pytest.fixture
def payment():
    return SimpleNamespace(
        id=uuid4(),
        organization_id=uuid4(),
        plan_id=uuid4(),
        subscription_id=None,
        provider="mpesa",
        amount=150000,
        status="pending",
        checkout_request_id="checkout-123",
        merchant_request_id="merchant-123",
        provider_result_code=None,
        provider_result_description=None,
        provider_receipt_number=None,
        callback_received_at=None,
    )


@pytest.fixture
def db(payment):
    session = Mock()
    session.scalar.return_value = payment
    return session


def make_callback(
    result_code=0,
    result_description="The service request is processed successfully.",
    amount=1500,
    receipt="ABC123XYZ",
):
    metadata = None

    if result_code == 0:
        metadata = MpesaCallbackMetadata(
            items=[
                MpesaCallbackMetadataItem(name="Amount", value=amount),
                MpesaCallbackMetadataItem(
                    name="MpesaReceiptNumber",
                    value=receipt,
                ),
            ]
        )

    return MpesaSTKCallback(
        MerchantRequestID="merchant-123",
        CheckoutRequestID="checkout-123",
        ResultCode=result_code,
        ResultDesc=result_description,
        CallbackMetadata=metadata,
    )


def test_successful_callback_records_evidence_without_completing_payment(
    db, payment
):
    callback = make_callback()

    result = process_mpesa_callback(db, callback)

    assert result is payment
    assert payment.provider_result_code == 0
    assert (
        payment.provider_result_description
        == "The service request is processed successfully."
    )
    assert payment.provider_receipt_number == "ABC123XYZ"
    assert payment.callback_received_at is not None

    # Callback evidence must not complete payment or activate subscription.
    assert payment.status == "pending"
    assert payment.subscription_id is None

    db.add.assert_called_once_with(payment)
    db.commit.assert_called_once()
    db.refresh.assert_called_once_with(payment)


def test_failed_callback_records_result_without_metadata(db, payment):
    callback = make_callback(
        result_code=1032,
        result_description="Request cancelled by user.",
    )

    result = process_mpesa_callback(db, callback)

    assert result is payment
    assert payment.provider_result_code == 1032
    assert payment.provider_result_description == (
        "Request cancelled by user."
    )
    assert payment.provider_receipt_number is None
    assert payment.callback_received_at is not None
    assert payment.status == "pending"

    db.commit.assert_called_once()


def test_unknown_checkout_request_is_rejected(db):
    db.scalar.return_value = None

    with pytest.raises(MpesaCallbackPaymentNotFoundError):
        process_mpesa_callback(db, make_callback())

    db.commit.assert_not_called()


def test_merchant_request_id_mismatch_is_rejected(db):
    callback = make_callback()
    callback.merchant_request_id = "different-merchant"

    with pytest.raises(MpesaCallbackMismatchError):
        process_mpesa_callback(db, callback)

    db.commit.assert_not_called()


def test_callback_amount_mismatch_is_rejected(db, payment):
    callback = make_callback(amount=1499)

    with pytest.raises(MpesaCallbackMismatchError):
        process_mpesa_callback(db, callback)

    assert payment.provider_result_code is None
    db.commit.assert_not_called()


def test_duplicate_callback_is_idempotent(db, payment):
    payment.provider_result_code = 0
    payment.provider_result_description = (
        "The service request is processed successfully."
    )
    payment.provider_receipt_number = "ABC123XYZ"
    payment.callback_received_at = datetime.now(timezone.utc)

    original_timestamp = payment.callback_received_at

    result = process_mpesa_callback(db, make_callback())

    assert result is payment
    assert payment.callback_received_at == original_timestamp
    db.commit.assert_not_called()
    db.refresh.assert_not_called()


def test_conflicting_callback_is_rejected(db, payment):
    payment.provider_result_code = 0
    payment.provider_result_description = (
        "The service request is processed successfully."
    )
    payment.provider_receipt_number = "ABC123XYZ"
    payment.callback_received_at = datetime.now(timezone.utc)

    conflicting_callback = make_callback(
        result_description="Different callback description."
    )

    with pytest.raises(MpesaCallbackConflictError):
        process_mpesa_callback(db, conflicting_callback)

    db.commit.assert_not_called()


def test_successful_callback_requires_receipt_metadata(db, payment):
    callback = MpesaSTKCallback(
        MerchantRequestID="merchant-123",
        CheckoutRequestID="checkout-123",
        ResultCode=0,
        ResultDesc="Success",
        CallbackMetadata=MpesaCallbackMetadata(
            items=[
                MpesaCallbackMetadataItem(name="Amount", value=1500),
            ]
        ),
    )

    with pytest.raises(MpesaCallbackMismatchError):
        process_mpesa_callback(db, callback)

    db.commit.assert_not_called()


def test_amount_must_be_whole_kes_integer(db):
    callback = make_callback(amount=True)

    with pytest.raises(MpesaCallbackMismatchError):
        process_mpesa_callback(db, callback)

    db.commit.assert_not_called()
