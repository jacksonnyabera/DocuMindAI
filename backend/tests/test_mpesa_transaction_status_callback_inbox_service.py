import hashlib
import json
from unittest.mock import MagicMock, Mock

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.mpesa_transaction_status_callback_inbox import (
    MpesaTransactionStatusCallbackInbox,
)
from app.schemas.mpesa_callback import (
    MpesaTransactionStatusResult,
    MpesaTransactionStatusResultParameter,
    MpesaTransactionStatusResultParameters,
)
from app.services.mpesa_transaction_status_callback_inbox_service import (
    persist_mpesa_transaction_status_callback,
)


def make_callback() -> MpesaTransactionStatusResult:
    return MpesaTransactionStatusResult(
        result_type=0,
        result_code=0,
        result_description="The service request is processed successfully.",
        originator_conversation_id="originator-123",
        conversation_id="conversation-123",
        transaction_id="ABC123",
        result_parameters=MpesaTransactionStatusResultParameters(
            items=[
                MpesaTransactionStatusResultParameter(
                    key="Amount",
                    value=1500,
                ),
                MpesaTransactionStatusResultParameter(
                    key="ReceiptNo",
                    value="ABC123",
                ),
                MpesaTransactionStatusResultParameter(
                    key="TransactionStatus",
                    value="Completed",
                ),
            ]
        ),
    )


def make_db():
    db = Mock()
    db.begin_nested.return_value = MagicMock()
    return db


def test_new_callback_is_persisted_as_received():
    db = make_db()
    callback = make_callback()

    result = persist_mpesa_transaction_status_callback(db, callback)

    assert isinstance(result, MpesaTransactionStatusCallbackInbox)
    assert result.originator_conversation_id == "originator-123"
    assert result.conversation_id == "conversation-123"
    assert result.transaction_id == "ABC123"
    assert result.status == "received"
    assert result.processing_error is None
    assert result.processed_at is None

    db.add.assert_called_once_with(result)
    db.flush.assert_called_once()
    db.commit.assert_called_once()
    db.refresh.assert_called_once_with(result)


def test_callback_payload_and_hash_are_deterministic():
    db = make_db()
    callback = make_callback()

    result = persist_mpesa_transaction_status_callback(db, callback)

    expected_payload = callback.model_dump(
        mode="json",
        by_alias=True,
        exclude_none=False,
    )

    canonical_payload = json.dumps(
        expected_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    expected_hash = hashlib.sha256(
        canonical_payload.encode("utf-8")
    ).hexdigest()

    assert result.payload == expected_payload
    assert result.payload_hash == expected_hash
    assert len(result.payload_hash) == 64


def test_duplicate_payload_returns_existing_inbox_record():
    db = make_db()
    existing = Mock(spec=MpesaTransactionStatusCallbackInbox)

    db.flush.side_effect = IntegrityError(
        "INSERT",
        {},
        Exception("duplicate payload hash"),
    )
    db.scalar.return_value = existing

    result = persist_mpesa_transaction_status_callback(
        db,
        make_callback(),
    )

    assert result is existing
    db.add.assert_called_once()
    db.flush.assert_called_once()
    db.scalar.assert_called_once()
    db.commit.assert_called_once()
    db.refresh.assert_not_called()
    db.rollback.assert_not_called()


def test_duplicate_hash_without_existing_record_raises():
    db = make_db()

    db.flush.side_effect = IntegrityError(
        "INSERT",
        {},
        Exception("unique constraint violation"),
    )
    db.scalar.return_value = None

    with pytest.raises(IntegrityError):
            persist_mpesa_transaction_status_callback(
            db,
            make_callback(),
        )

    db.rollback.assert_called_once()
    db.commit.assert_not_called()


def test_database_commit_failure_rolls_back():
    db = make_db()
    db.commit.side_effect = RuntimeError("Database unavailable")

    with pytest.raises(RuntimeError, match="Database unavailable"):
        persist_mpesa_transaction_status_callback(
            db,
            make_callback(),
        )

    db.rollback.assert_called_once()
