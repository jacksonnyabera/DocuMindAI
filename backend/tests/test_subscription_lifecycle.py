from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, delete
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db.base import Base
from app.models import Organization, Subscription, SubscriptionPlan
from app.services.subscription_lifecycle import expire_due_subscriptions


@pytest.fixture(scope="module")
def lifecycle_session_factory():
    source_url = make_url(str(settings.database_url))

    if not source_url.database:
        pytest.fail("Could not determine configured database name.")

    test_database = f"{source_url.database}_test"

    engine = create_engine(
        source_url.set(database=test_database),
        pool_size=3,
        max_overflow=2,
    )

    try:
        with engine.begin() as connection:
            database_name = connection.exec_driver_sql(
                "SELECT current_database()"
            ).scalar_one()

            if database_name != test_database:
                pytest.fail("Connected to an unexpected test database.")

            connection.exec_driver_sql(
                "CREATE EXTENSION IF NOT EXISTS vector"
            )

        Base.metadata.create_all(engine)

        yield sessionmaker(
            bind=engine,
            expire_on_commit=False,
        )

    finally:
        engine.dispose()


@pytest.fixture
def lifecycle_records(lifecycle_session_factory):
    factory = lifecycle_session_factory
    now = datetime.now(timezone.utc)
    plan_slug = f"lifecycle-test-{uuid4().hex}"

    organization_ids = []
    subscription_ids = []

    with factory() as db:
        plan = SubscriptionPlan(
            name="Lifecycle Test Plan",
            slug=plan_slug,
            currency="KES",
            monthly_price_amount=0,
            annual_price_amount=0,
            max_documents=10,
            max_storage_bytes=1024,
            monthly_ai_queries=10,
            monthly_pages_processed=10,
            is_active=True,
        )
        db.add(plan)
        db.flush()

        scenarios = [
            {
                "name": "due",
                "period_end": now - timedelta(seconds=1),
                "cancel": True,
            },
            {
                "name": "future",
                "period_end": now + timedelta(days=30),
                "cancel": True,
            },
            {
                "name": "not-scheduled",
                "period_end": now - timedelta(seconds=1),
                "cancel": False,
            },
        ]

        records = {}

        for scenario in scenarios:
            organization = Organization(
                name=f"Lifecycle {scenario['name']} {uuid4().hex[:8]}"
            )
            db.add(organization)
            db.flush()

            subscription = Subscription(
                organization_id=organization.id,
                plan_id=plan.id,
                status="active",
                billing_interval="monthly",
                currency="KES",
                price_amount=0,
                current_period_start=now - timedelta(days=30),
                current_period_end=scenario["period_end"],
                started_at=now - timedelta(days=30),
                cancel_at_period_end=scenario["cancel"],
            )
            db.add(subscription)
            db.flush()

            organization_ids.append(organization.id)
            subscription_ids.append(subscription.id)
            records[scenario["name"]] = subscription.id

        records["plan_id"] = plan.id
        records["plan_slug"] = plan_slug

        db.commit()

    yield factory, records

    with factory() as db:
        db.execute(
            delete(Subscription).where(
                Subscription.id.in_(subscription_ids)
            )
        )
        db.execute(
            delete(Organization).where(
                Organization.id.in_(organization_ids)
            )
        )
        db.execute(
            delete(SubscriptionPlan).where(
                SubscriptionPlan.id == records["plan_id"]
            )
        )
        db.commit()


def test_expires_due_scheduled_subscription(lifecycle_records):
    factory, records = lifecycle_records
    now = datetime.now(timezone.utc)

    with factory() as db:
        expired_count = expire_due_subscriptions(db, now=now)
        db.commit()

    assert expired_count == 1

    with factory() as db:
        subscription = db.get(Subscription, records["due"])

        assert subscription is not None
        assert subscription.status == "expired"
        assert subscription.ended_at == now
        assert subscription.cancel_at_period_end is True


def test_does_not_expire_future_subscription(lifecycle_records):
    factory, records = lifecycle_records

    with factory() as db:
        expired_count = expire_due_subscriptions(db)
        db.commit()

    with factory() as db:
        subscription = db.get(Subscription, records["future"])

        assert expired_count == 1
        assert subscription.status == "active"
        assert subscription.ended_at is None


def test_does_not_expire_subscription_without_scheduled_cancellation(
    lifecycle_records,
):
    factory, records = lifecycle_records

    with factory() as db:
        expire_due_subscriptions(db)
        db.commit()

    with factory() as db:
        subscription = db.get(
            Subscription,
            records["not-scheduled"],
        )

        assert subscription.status == "active"
        assert subscription.ended_at is None


def test_expiration_is_idempotent(lifecycle_records):
    factory, records = lifecycle_records

    with factory() as db:
        first_count = expire_due_subscriptions(db)
        db.commit()

    with factory() as db:
        second_count = expire_due_subscriptions(db)
        db.commit()

    assert first_count == 1
    assert second_count == 0

    with factory() as db:
        subscription = db.get(Subscription, records["due"])

        assert subscription.status == "expired"
        assert subscription.ended_at is not None
