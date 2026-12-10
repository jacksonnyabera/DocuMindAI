from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.services.mpesa_oauth import MpesaOAuthServiceError
from app.services.mpesa_stk import MpesaSTKProviderError, MpesaSTKResult
from app.services.mpesa_payment_service import (
    MpesaPaymentAlreadyInProgressError,
    MpesaPaymentInitiationError,
    initiate_mpesa_payment,
)


@pytest.fixture
def payment():
    return SimpleNamespace(
        id=uuid4(),
        organization_id=uuid4(),
        plan_id=uuid4(),
        amount=150000,
        checkout_request_id=None,
        merchant_request_id=None,
        failure_reason=None,
        status="pending",
    )


@pytest.fixture
def user(payment):
    return SimpleNamespace(
        organization_id=payment.organization_id,
        role="owner",
    )


@pytest.fixture
def db():
    session = Mock()
    session.scalar.return_value = None
    return session


@pytest.fixture
def stk_client():
    client = Mock()
    client.initiate_stk_push.return_value = MpesaSTKResult(
        merchant_request_id="merchant-123",
        checkout_request_id="checkout-456",
        response_code="0",
        response_description="Accepted",
        customer_message="Request accepted",
    )
    return client


def call_service(db, user, payment, stk_client, monkeypatch):
    monkeypatch.setattr(
        "app.services.mpesa_payment_service.create_pending_payment",
        lambda *args, **kwargs: payment,
    )

    return initiate_mpesa_payment(
        db,
        current_user=user,
        plan_id=payment.plan_id,
        billing_interval="monthly",
        idempotency_key="test-idempotency-key",
        phone_number="0712345678",
        stk_client=stk_client,
    )


def test_successful_initiation_persists_provider_ids(
    db, user, payment, stk_client, monkeypatch
):
    result = call_service(db, user, payment, stk_client, monkeypatch)

    assert result is payment
    assert payment.checkout_request_id == "checkout-456"
    assert payment.merchant_request_id == "merchant-123"
    assert payment.status == "pending"
    assert payment.failure_reason is None

    stk_client.initiate_stk_push.assert_called_once_with(
        phone_number="0712345678",
        amount=150000 // 100,
        account_reference=f"DM{payment.id.hex[:10].upper()}",
        transaction_description="Subscription",
    )

    assert db.commit.call_count == 2
    db.refresh.assert_called_once_with(payment)


def test_existing_payment_with_checkout_id_does_not_send_another_prompt(
    db, user, payment, stk_client, monkeypatch
):
    payment.checkout_request_id = "checkout-existing"
    db.scalar.return_value = payment

    result = call_service(db, user, payment, stk_client, monkeypatch)

    assert result is payment
    stk_client.initiate_stk_push.assert_not_called()


def test_existing_payment_without_checkout_id_is_not_retried(
    db, user, payment, stk_client, monkeypatch
):
    db.scalar.return_value = payment

    with pytest.raises(MpesaPaymentAlreadyInProgressError):
        call_service(db, user, payment, stk_client, monkeypatch)

    stk_client.initiate_stk_push.assert_not_called()


@pytest.mark.parametrize(
    "provider_error",
    [
        MpesaSTKProviderError("Provider unavailable"),
        MpesaOAuthServiceError("OAuth unavailable"),
    ],
)
def test_provider_error_keeps_payment_pending_and_blocks_blind_retry(
    provider_error, db, user, payment, stk_client, monkeypatch
):
    stk_client.initiate_stk_push.side_effect = provider_error

    with pytest.raises(MpesaPaymentInitiationError):
        call_service(db, user, payment, stk_client, monkeypatch)

    assert payment.status == "pending"
    assert payment.failure_reason is not None
    assert "outcome could not be confirmed" in payment.failure_reason
    assert db.commit.call_count == 2


def test_payment_is_committed_before_provider_request(
    db, user, payment, stk_client, monkeypatch
):
    def provider_call(**kwargs):
        assert db.commit.call_count == 1
        return stk_client.initiate_stk_push.return_value

    stk_client.initiate_stk_push.side_effect = provider_call

    call_service(db, user, payment, stk_client, monkeypatch)

    assert db.commit.call_count == 2


def test_concurrent_idempotency_conflict_does_not_send_prompt(
    db, user, payment, stk_client, monkeypatch
):
    monkeypatch.setattr(
        "app.services.mpesa_payment_service.create_pending_payment",
        lambda *args, **kwargs: payment,
    )

    db.commit.side_effect = IntegrityError(
        "duplicate",
        {},
        Exception("duplicate"),
    )
    db.scalar.side_effect = [None, payment]

    with pytest.raises(MpesaPaymentAlreadyInProgressError):
        initiate_mpesa_payment(
            db,
            current_user=user,
            plan_id=payment.plan_id,
            billing_interval="monthly",
            idempotency_key="test-idempotency-key",
            phone_number="0712345678",
            stk_client=stk_client,
        )

    stk_client.initiate_stk_push.assert_not_called()