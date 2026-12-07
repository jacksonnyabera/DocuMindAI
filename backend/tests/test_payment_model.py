from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Organization, Payment, Subscription, SubscriptionPlan


def create_plan(db):
    plan = SubscriptionPlan(
        name="Payment Test Plan",
        slug=f"payment-test-{uuid4().hex}",
        currency="KES",
        monthly_price_amount=150000,
        annual_price_amount=1500000,
        max_documents=100,
        max_storage_bytes=1024 * 1024,
        monthly_ai_queries=500,
        monthly_pages_processed=2000,
        is_active=True,
    )
    db.add(plan)
    db.flush()
    return plan


def create_subscription(db, organization, plan):
    now = datetime.now(timezone.utc)

    subscription = Subscription(
        organization_id=organization.id,
        plan_id=plan.id,
        status="active",
        billing_interval="monthly",
        currency="KES",
        price_amount=150000,
        current_period_start=now,
        current_period_end=now + timedelta(days=30),
        started_at=now,
    )
    db.add(subscription)
    db.flush()
    return subscription


def create_payment(organization, plan, **overrides):
    values = {
        "organization_id": organization.id,
        "plan_id": plan.id,
        "provider": "mpesa",
        "status": "pending",
        "billing_interval": "monthly",
        "currency": "KES",
        "amount": 150000,
    }
    values.update(overrides)
    return Payment(**values)


def test_creates_pending_payment(db, organization):
    plan = create_plan(db)

    payment = create_payment(organization, plan)
    db.add(payment)
    db.flush()

    assert payment.id is not None
    assert payment.status == "pending"
    assert payment.provider == "mpesa"
    assert payment.currency == "KES"
    assert payment.amount == 150000
    assert payment.subscription_id is None


@pytest.mark.parametrize("amount", [0, -1])
def test_rejects_nonpositive_payment_amount(db, organization, amount):
    plan = create_plan(db)

    db.add(create_payment(organization, plan, amount=amount))

    with pytest.raises(IntegrityError):
        db.flush()

    db.rollback()


@pytest.mark.parametrize(
    "status",
    ["processing", "success", "refunded", ""],
)
def test_rejects_invalid_payment_status(db, organization, status):
    plan = create_plan(db)

    db.add(create_payment(organization, plan, status=status))

    with pytest.raises(IntegrityError):
        db.flush()

    db.rollback()


@pytest.mark.parametrize("billing_interval", ["weekly", "quarterly", ""])
def test_rejects_invalid_billing_interval(
    db,
    organization,
    billing_interval,
):
    plan = create_plan(db)

    db.add(
        create_payment(
            organization,
            plan,
            billing_interval=billing_interval,
        )
    )

    with pytest.raises(IntegrityError):
        db.flush()

    db.rollback()


def test_rejects_duplicate_mpesa_provider_reference(db, organization):
    plan = create_plan(db)
    reference = f"MPESA-{uuid4().hex[:12]}"

    first_payment = create_payment(
        organization,
        plan,
        provider_reference=reference,
    )
    db.add(first_payment)
    db.flush()

    second_payment = create_payment(
        organization,
        plan,
        provider_reference=reference,
    )
    db.add(second_payment)

    with pytest.raises(IntegrityError):
        db.flush()

    db.rollback()


def test_rejects_subscription_from_another_organization(
    db,
    organization,
):
    plan = create_plan(db)

    other_organization = Organization(
        name=f"Other Payment Organization {uuid4().hex[:8]}"
    )
    db.add(other_organization)
    db.flush()

    other_subscription = create_subscription(
        db,
        other_organization,
        plan,
    )

    payment = create_payment(
        organization,
        plan,
        subscription_id=other_subscription.id,
    )
    db.add(payment)

    with pytest.raises(IntegrityError):
        db.flush()

    db.rollback()
