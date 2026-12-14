import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select

from app.models.invoice import Invoice
from app.models.mpesa_transaction_status_check import (
    MpesaTransactionStatusCheck,
)
from app.models.payment import Payment
from app.models.subscription import Subscription
from app.models.subscription_plan import SubscriptionPlan
from app.services.mpesa_payment_reconciliation import (
    MpesaPaymentNotVerifiedError,
    reconcile_verified_mpesa_payment,
)


def create_verified_payment(db, organization):
    receipt = f"QK{uuid.uuid4().hex[:8].upper()}"

    plan = SubscriptionPlan(
        name="Professional",
        slug=f"professional-{uuid.uuid4().hex[:8]}",
        currency="KES",
        monthly_price_amount=150000,
        annual_price_amount=1500000,
        is_active=True,
    )
    db.add(plan)
    db.flush()

    payment = Payment(
        organization_id=organization.id,
        plan_id=plan.id,
        provider="mpesa",
        status="pending",
        billing_interval="monthly",
        currency="KES",
        amount=150000,
        provider_receipt_number=receipt,
        idempotency_key=f"test-{uuid.uuid4()}",
    )
    db.add(payment)
    db.flush()

    status_check = MpesaTransactionStatusCheck(
        payment_id=payment.id,
        transaction_id=receipt,
        status="succeeded",
        result_code=0,
        result_description="The service request is processed successfully.",
        returned_receipt_number=receipt,
        returned_amount_kes=1500,
        transaction_status="Completed",
        callback_received_at=datetime.now(timezone.utc),
    )
    db.add(status_check)
    db.flush()

    return payment, plan, receipt


def test_successful_reconciliation_creates_subscription_and_invoice(
    db,
    organization,
):
    payment, plan, receipt = create_verified_payment(db, organization)
    now = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)

    subscription = reconcile_verified_mpesa_payment(
        db,
        payment.id,
        now=now,
    )

    db.refresh(payment)

    invoice = db.scalar(
        select(Invoice).where(Invoice.payment_id == payment.id)
    )

    assert payment.status == "completed"
    assert payment.subscription_id == subscription.id
    assert payment.provider_reference == receipt

    assert subscription.organization_id == organization.id
    assert subscription.plan_id == plan.id
    assert subscription.status == "active"
    assert subscription.current_period_start == now

    assert invoice is not None
    assert invoice.organization_id == organization.id
    assert invoice.payment_id == payment.id
    assert invoice.plan_name == plan.name
    assert invoice.billing_interval == "monthly"
    assert invoice.currency == "KES"
    assert invoice.amount == 150000
    assert invoice.payment_reference == receipt
    assert invoice.billing_period_start == subscription.current_period_start
    assert invoice.billing_period_end == subscription.current_period_end
    assert invoice.invoice_number.startswith("INV-")


def test_reconciliation_replay_does_not_create_duplicate_invoice(
    db,
    organization,
):
    payment, _, _ = create_verified_payment(db, organization)
    now = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)

    first_subscription = reconcile_verified_mpesa_payment(
        db,
        payment.id,
        now=now,
    )

    second_subscription = reconcile_verified_mpesa_payment(
        db,
        payment.id,
        now=now,
    )

    invoice_count = db.scalar(
        select(func.count())
        .select_from(Invoice)
        .where(Invoice.payment_id == payment.id)
    )

    subscription_count = db.scalar(
        select(func.count())
        .select_from(Subscription)
        .where(Subscription.organization_id == payment.organization_id)
    )

    assert second_subscription.id == first_subscription.id
    assert invoice_count == 1
    assert subscription_count == 1


def test_unverified_payment_does_not_create_subscription_or_invoice(
    db,
    organization,
):
    payment, _, _ = create_verified_payment(db, organization)

    status_check = db.scalar(
        select(MpesaTransactionStatusCheck).where(
            MpesaTransactionStatusCheck.payment_id == payment.id
        )
    )
    status_check.returned_amount_kes = 999
    db.flush()

    db.commit()

    with pytest.raises(MpesaPaymentNotVerifiedError):
        reconcile_verified_mpesa_payment(
            db,
            payment.id,
            now=datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc),
        )

    db.refresh(payment)

    assert payment.status == "pending"
    assert payment.subscription_id is None

    assert db.scalar(
        select(func.count())
        .select_from(Subscription)
        .where(Subscription.organization_id == payment.organization_id)
    ) == 0

    assert db.scalar(
        select(func.count())
        .select_from(Invoice)
        .where(Invoice.payment_id == payment.id)
    ) == 0
