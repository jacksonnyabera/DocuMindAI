from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.models.payment import Payment
from app.services.payment_service import (
    PaymentAuthorizationError,
    PaymentConfigurationError,
    PaymentIdempotencyConflictError,
    PaymentPlanUnavailableError,
    create_pending_payment,
)


@pytest.fixture
def payment_context():
    organization_id = uuid4()
    plan_id = uuid4()

    user = SimpleNamespace(
        id=uuid4(),
        organization_id=organization_id,
        role="owner",
    )

    plan = SimpleNamespace(
        id=plan_id,
        is_active=True,
        currency="KES",
        monthly_price_amount=250000,
        annual_price_amount=2500000,
    )

    db = Mock()

    return db, user, plan


def test_owner_can_create_monthly_pending_payment(payment_context):
    db, user, plan = payment_context
    db.scalar.side_effect = [None, plan]

    payment = create_pending_payment(
        db,
        current_user=user,
        plan_id=plan.id,
        billing_interval="monthly",
        idempotency_key="monthly-payment-001",
    )

    assert isinstance(payment, Payment)
    assert payment.organization_id == user.organization_id
    assert payment.plan_id == plan.id
    assert payment.amount == 250000
    assert payment.currency == "KES"
    assert payment.billing_interval == "monthly"
    assert payment.provider == "mpesa"
    assert payment.status == "pending"
    assert payment.idempotency_key == "monthly-payment-001"

    db.add.assert_called_once_with(payment)
    db.flush.assert_called_once()


def test_owner_can_create_annual_pending_payment(payment_context):
    db, user, plan = payment_context
    db.scalar.side_effect = [None, plan]

    payment = create_pending_payment(
        db,
        current_user=user,
        plan_id=plan.id,
        billing_interval="annual",
        idempotency_key="annual-payment-001",
    )

    assert payment.amount == 2500000
    assert payment.billing_interval == "annual"
    db.add.assert_called_once_with(payment)
    db.flush.assert_called_once()


def test_non_owner_cannot_create_payment(payment_context):
    db, user, plan = payment_context
    user.role = "admin"

    with pytest.raises(PaymentAuthorizationError):
        create_pending_payment(
            db,
            current_user=user,
            plan_id=plan.id,
            billing_interval="monthly",
            idempotency_key="payment-002",
        )

    db.scalar.assert_not_called()
    db.add.assert_not_called()


def test_unavailable_plan_is_rejected(payment_context):
    db, user, plan = payment_context
    db.scalar.side_effect = [None, None]

    with pytest.raises(PaymentPlanUnavailableError):
        create_pending_payment(
            db,
            current_user=user,
            plan_id=plan.id,
            billing_interval="monthly",
            idempotency_key="payment-003",
        )

    db.add.assert_not_called()


def test_zero_price_plan_cannot_create_payment(payment_context):
    db, user, plan = payment_context
    plan.monthly_price_amount = 0
    db.scalar.side_effect = [None, plan]

    with pytest.raises(PaymentConfigurationError):
        create_pending_payment(
            db,
            current_user=user,
            plan_id=plan.id,
            billing_interval="monthly",
            idempotency_key="payment-004",
        )

    db.add.assert_not_called()


def test_existing_idempotent_payment_is_returned(payment_context):
    db, user, plan = payment_context

    existing_payment = SimpleNamespace(
        plan_id=plan.id,
        billing_interval="monthly",
        provider="mpesa",
    )

    db.scalar.return_value = existing_payment

    payment = create_pending_payment(
        db,
        current_user=user,
        plan_id=plan.id,
        billing_interval="monthly",
        idempotency_key="payment-005",
    )

    assert payment is existing_payment
    db.scalar.assert_called_once()
    db.add.assert_not_called()
    db.flush.assert_not_called()


def test_idempotency_key_cannot_be_reused_for_another_plan(payment_context):
    db, user, plan = payment_context

    existing_payment = SimpleNamespace(
        plan_id=uuid4(),
        billing_interval="monthly",
        provider="mpesa",
    )

    db.scalar.return_value = existing_payment

    with pytest.raises(PaymentIdempotencyConflictError):
        create_pending_payment(
            db,
            current_user=user,
            plan_id=plan.id,
            billing_interval="monthly",
            idempotency_key="payment-006",
        )

    db.add.assert_not_called()


def test_invalid_billing_interval_is_rejected(payment_context):
    db, user, plan = payment_context

    with pytest.raises(PaymentConfigurationError):
        create_pending_payment(
            db,
            current_user=user,
            plan_id=plan.id,
            billing_interval="weekly",
            idempotency_key="payment-007",
        )

    db.scalar.assert_not_called()
    db.add.assert_not_called()


def test_empty_idempotency_key_is_rejected(payment_context):
    db, user, plan = payment_context

    with pytest.raises(PaymentConfigurationError):
        create_pending_payment(
            db,
            current_user=user,
            plan_id=plan.id,
            billing_interval="monthly",
            idempotency_key="   ",
        )

    db.scalar.assert_not_called()
    db.add.assert_not_called()
