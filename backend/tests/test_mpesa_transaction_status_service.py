
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.mpesa_transaction_status_check import (
    MpesaTransactionStatusCheck,
)
from app.services.mpesa_transaction_status_service import (
    MpesaTransactionStatusAlreadyPendingError,
    MpesaTransactionStatusPaymentNotEligibleError,
    MpesaTransactionStatusPaymentNotFoundError,
    request_mpesa_transaction_status,
)


@pytest.fixture
def payment():
    return SimpleNamespace(
        id=uuid4(),
        provider="mpesa",
        status="pending",
        currency="KES",
        provider_result_code=0,
        callback_received_at=datetime.now(timezone.utc),
        provider_receipt_number="ABC123XYZ",
    )


@pytest.fixture
def db(payment):
    session = Mock()
    session.scalar.side_effect = [payment]
    return session


@pytest.fixture
def client():
    provider = Mock()
    provider.query_transaction_status.return_value = SimpleNamespace(
        conversation_id="conversation-123",
        originator_conversation_id="originator-456",
        is_accepted=True,
    )
    return provider


def test_accepted_request_is_persisted(db, payment, client):
    result = request_mpesa_transaction_status(
        db,
        payment.id,
        client,
    )

    assert isinstance(result, MpesaTransactionStatusCheck)
    assert result.payment_id == payment.id
    assert result.transaction_id == "ABC123XYZ"
    assert result.conversation_id == "conversation-123"
    assert result.originator_conversation_id == "originator-456"
    assert result.status == "pending"

    client.query_transaction_status.assert_called_once_with(
        transaction_id="ABC123XYZ"
    )

    db.add.assert_called_once()
    reservation = db.add.call_args.args[0]
    assert reservation.status == "pending"

    assert db.commit.call_count == 2
    assert db.refresh.call_count == 2
    db.rollback.assert_not_called()


def test_missing_payment_is_rejected(db, client):
    db.scalar.side_effect = [None]

    with pytest.raises(MpesaTransactionStatusPaymentNotFoundError):
        request_mpesa_transaction_status(
            db,
            uuid4(),
            client,
        )

    client.query_transaction_status.assert_not_called()
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {"provider": "other"},
        {"status": "completed"},
        {"status": "failed"},
        {"currency": "USD"},
        {"provider_result_code": 1032},
        {"callback_received_at": None},
        {"provider_receipt_number": None},
        {"provider_receipt_number": ""},
    ],
)
def test_ineligible_payment_is_rejected(db, payment, client, changes):
    for field, value in changes.items():
        setattr(payment, field, value)

    with pytest.raises(MpesaTransactionStatusPaymentNotEligibleError):
        request_mpesa_transaction_status(
            db,
            payment.id,
            client,
        )

    client.query_transaction_status.assert_not_called()
    db.add.assert_not_called()
    db.commit.assert_not_called()


def test_duplicate_active_request_is_rejected(
    db,
    payment,
    client,
):
    existing = Mock(spec=MpesaTransactionStatusCheck)

    db.commit.side_effect = IntegrityError(
        "INSERT",
        {},
        Exception("unique constraint violation"),
    )
    db.scalar.side_effect = [payment, existing]

    with pytest.raises(MpesaTransactionStatusAlreadyPendingError):
        request_mpesa_transaction_status(
            db,
            payment.id,
            client,
        )

    db.rollback.assert_called_once()
    client.query_transaction_status.assert_not_called()


def test_provider_failure_keeps_reservation(db, payment, client):
    client.query_transaction_status.side_effect = RuntimeError(
        "Provider unavailable"
    )

    with pytest.raises(RuntimeError):
        request_mpesa_transaction_status(
            db,
            payment.id,
            client,
        )

    db.add.assert_called_once()
    db.commit.assert_called_once()

    reservation = db.add.call_args.args[0]
    assert reservation.status == "requesting"
    assert reservation.payment_id == payment.id
    assert reservation.transaction_id == "ABC123XYZ"

    db.rollback.assert_not_called()


def test_reservation_database_failure_rolls_back(
    db,
    payment,
    client,
):
    db.commit.side_effect = RuntimeError(
        "Database unavailable"
    )

    with pytest.raises(RuntimeError):
        request_mpesa_transaction_status(
            db,
            payment.id,
            client,
        )

    db.rollback.assert_called_once()
    client.query_transaction_status.assert_not_called()


def test_rejected_provider_response_marks_reservation_rejected(
    db,
    payment,
    client,
):
    client.query_transaction_status.return_value = SimpleNamespace(
        conversation_id="",
        originator_conversation_id="",
        is_accepted=False,
    )

    from app.services.mpesa_transaction_status_service import (
        MpesaTransactionStatusServiceError,
    )

    with pytest.raises(MpesaTransactionStatusServiceError):
        request_mpesa_transaction_status(
            db,
            payment.id,
            client,
        )

    reservation = db.add.call_args.args[0]
    assert reservation.status == "rejected"
    assert db.commit.call_count == 2
