
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.schemas.mpesa_callback import (
    MpesaTransactionStatusResult,
    MpesaTransactionStatusResultParameter,
    MpesaTransactionStatusResultParameters,
)
from app.services.mpesa_transaction_status_callback_service import (
    MpesaTransactionStatusCallbackConflictError,
    MpesaTransactionStatusCallbackMismatchError,
    MpesaTransactionStatusCheckNotFoundError,
    process_mpesa_transaction_status_callback,
)


def make_callback(
    *,
    result_code: int = 0,
    result_description: str = "The service request is processed successfully.",
    transaction_id: str = "ABC123",
    originator_conversation_id: str = "originator-123",
    conversation_id: str = "conversation-123",
    parameters: list[tuple[str, object]] | None = None,
) -> MpesaTransactionStatusResult:
    result_parameters = None

    if parameters is not None:
        result_parameters = MpesaTransactionStatusResultParameters(
            items=[
                MpesaTransactionStatusResultParameter(
                    key=key,
                    value=value,
                )
                for key, value in parameters
            ]
        )

    return MpesaTransactionStatusResult(
        result_type=0,
        result_code=result_code,
        result_description=result_description,
        originator_conversation_id=originator_conversation_id,
        conversation_id=conversation_id,
        transaction_id=transaction_id,
        result_parameters=result_parameters,
    )


def successful_callback(**overrides) -> MpesaTransactionStatusResult:
    values = {
        "parameters": [
            ("Amount", 1500),
            ("ReceiptNo", "ABC123"),
            ("TransactionStatus", "Completed"),
        ]
    }
    values.update(overrides)
    return make_callback(**values)


def make_status_check(**overrides):
    values = {
        "id": uuid4(),
        "payment_id": uuid4(),
        "transaction_id": "ABC123",
        "originator_conversation_id": "originator-123",
        "conversation_id": "conversation-123",
        "status": "pending",
        "result_code": None,
        "result_description": None,
        "returned_receipt_number": None,
        "returned_amount_kes": None,
        "transaction_status": None,
        "callback_received_at": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def make_payment(**overrides):
    values = {
        "id": uuid4(),
        "provider": "mpesa",
        "status": "pending",
        "currency": "KES",
        "amount": 150000,
        "provider_result_code": 0,
        "callback_received_at": datetime.now(timezone.utc),
        "provider_receipt_number": "ABC123",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def make_db(status_check=None, payment=None):
    db = Mock()
    db.scalar.side_effect = [status_check, payment]
    return db


def test_successful_callback_records_verification_evidence():
    status_check = make_status_check()
    payment = make_payment()
    db = make_db(status_check, payment)

    result = process_mpesa_transaction_status_callback(
        db,
        successful_callback(),
    )

    assert result is status_check
    assert status_check.status == "succeeded"
    assert status_check.result_code == 0
    assert status_check.returned_receipt_number == "ABC123"
    assert status_check.returned_amount_kes == 1500
    assert status_check.transaction_status == "Completed"
    assert status_check.callback_received_at is not None

    # Independent verification must not complete the payment.
    assert payment.status == "pending"

    db.commit.assert_called_once()
    db.refresh.assert_called_once_with(status_check)


def test_nonzero_result_code_records_failed_status_check():
    status_check = make_status_check()
    payment = make_payment()
    db = make_db(status_check, payment)

    callback = make_callback(
        result_code=1032,
        result_description="Transaction status could not be retrieved.",
    )

    result = process_mpesa_transaction_status_callback(db, callback)

    assert result.status == "failed"
    assert result.result_code == 1032
    assert result.returned_receipt_number is None
    assert result.returned_amount_kes is None
    assert result.transaction_status is None
    assert result.callback_received_at is not None

    assert payment.status == "pending"
    db.commit.assert_called_once()


def test_unknown_conversation_ids_are_rejected():
    db = make_db()

    with pytest.raises(MpesaTransactionStatusCheckNotFoundError):
        process_mpesa_transaction_status_callback(
            db,
            successful_callback(
                originator_conversation_id="unknown-originator",
            ),
        )

    db.commit.assert_not_called()


def test_mismatched_conversation_id_is_rejected():
    status_check = make_status_check()
    db = make_db(status_check, make_payment())

    with pytest.raises(MpesaTransactionStatusCheckNotFoundError):
        process_mpesa_transaction_status_callback(
            db,
            successful_callback(
                conversation_id="wrong-conversation",
            ),
        )

    db.commit.assert_not_called()


def test_mismatched_transaction_id_is_rejected():
    status_check = make_status_check()
    db = make_db(status_check)

    with pytest.raises(MpesaTransactionStatusCallbackMismatchError):
        process_mpesa_transaction_status_callback(
            db,
            successful_callback(transaction_id="WRONG123"),
        )

    db.commit.assert_not_called()


def test_missing_payment_is_rejected():
    status_check = make_status_check()
    db = make_db(status_check, None)

    with pytest.raises(MpesaTransactionStatusCallbackMismatchError):
        process_mpesa_transaction_status_callback(
            db,
            successful_callback(),
        )

    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "payment_changes",
    [
        {"provider": "other"},
        {"status": "completed"},
        {"provider_result_code": 1032},
        {"callback_received_at": None},
        {"provider_receipt_number": "DIFFERENT"},
    ],
)
def test_payment_not_matching_original_stk_callback_is_rejected(
    payment_changes,
):
    status_check = make_status_check()
    payment = make_payment(**payment_changes)
    db = make_db(status_check, payment)

    with pytest.raises(MpesaTransactionStatusCallbackMismatchError):
        process_mpesa_transaction_status_callback(
            db,
            successful_callback(),
        )

    db.commit.assert_not_called()


def test_amount_mismatch_is_rejected():
    status_check = make_status_check()
    payment = make_payment()
    db = make_db(status_check, payment)

    callback = successful_callback(
        parameters=[
            ("Amount", 1499),
            ("ReceiptNo", "ABC123"),
            ("TransactionStatus", "Completed"),
        ]
    )

    with pytest.raises(MpesaTransactionStatusCallbackMismatchError):
        process_mpesa_transaction_status_callback(db, callback)

    db.commit.assert_not_called()


def test_receipt_mismatch_is_rejected():
    status_check = make_status_check()
    payment = make_payment()
    db = make_db(status_check, payment)

    callback = successful_callback(
        parameters=[
            ("Amount", 1500),
            ("ReceiptNo", "WRONG123"),
            ("TransactionStatus", "Completed"),
        ]
    )

    with pytest.raises(MpesaTransactionStatusCallbackMismatchError):
        process_mpesa_transaction_status_callback(db, callback)

    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "parameters",
    [
        [
            ("Amount", 1500),
            ("TransactionStatus", "Completed"),
        ],
        [
            ("Amount", 1500),
            ("ReceiptNo", "ABC123"),
            ("ReceiptNo", "ABC123"),
            ("TransactionStatus", "Completed"),
        ],
        [
            ("Amount", 1500),
            ("ReceiptNo", "ABC123"),
        ],
    ],
)
def test_missing_or_duplicate_result_parameters_are_rejected(parameters):
    status_check = make_status_check()
    payment = make_payment()
    db = make_db(status_check, payment)

    with pytest.raises(MpesaTransactionStatusCallbackMismatchError):
        process_mpesa_transaction_status_callback(
            db,
            successful_callback(parameters=parameters),
        )

    db.commit.assert_not_called()


def test_boolean_amount_is_rejected():
    status_check = make_status_check()
    payment = make_payment()
    db = make_db(status_check, payment)

    callback = successful_callback(
        parameters=[
            ("Amount", True),
            ("ReceiptNo", "ABC123"),
            ("TransactionStatus", "Completed"),
        ]
    )

    with pytest.raises(MpesaTransactionStatusCallbackMismatchError):
        process_mpesa_transaction_status_callback(db, callback)

    db.commit.assert_not_called()


def test_non_completed_transaction_status_is_rejected():
    status_check = make_status_check()
    payment = make_payment()
    db = make_db(status_check, payment)

    callback = successful_callback(
        parameters=[
            ("Amount", 1500),
            ("ReceiptNo", "ABC123"),
            ("TransactionStatus", "Failed"),
        ]
    )

    with pytest.raises(MpesaTransactionStatusCallbackMismatchError):
        process_mpesa_transaction_status_callback(db, callback)

    db.commit.assert_not_called()


def test_identical_duplicate_callback_is_idempotent():
    received_at = datetime.now(timezone.utc)
    status_check = make_status_check(
        status="succeeded",
        result_code=0,
        result_description=(
            "The service request is processed successfully."
        ),
        returned_receipt_number="ABC123",
        returned_amount_kes=1500,
        transaction_status="Completed",
        callback_received_at=received_at,
    )
    payment = make_payment()
    db = make_db(status_check, payment)

    result = process_mpesa_transaction_status_callback(
        db,
        successful_callback(),
    )

    assert result is status_check
    assert status_check.callback_received_at == received_at
    db.commit.assert_not_called()


def test_conflicting_duplicate_callback_is_rejected():
    status_check = make_status_check(
        status="succeeded",
        result_code=0,
        result_description="Original callback",
        returned_receipt_number="ABC123",
        returned_amount_kes=1500,
        transaction_status="Completed",
        callback_received_at=datetime.now(timezone.utc),
    )
    payment = make_payment()
    db = make_db(status_check, payment)

    with pytest.raises(MpesaTransactionStatusCallbackConflictError):
        process_mpesa_transaction_status_callback(
            db,
            successful_callback(
                result_description="Different callback",
            ),
        )

    db.commit.assert_not_called()


def test_database_failure_rolls_back():
    status_check = make_status_check()
    payment = make_payment()
    db = make_db(status_check, payment)
    db.commit.side_effect = RuntimeError("Database unavailable")

    with pytest.raises(RuntimeError, match="Database unavailable"):
        process_mpesa_transaction_status_callback(
            db,
            successful_callback(),
        )

    db.rollback.assert_called_once()
