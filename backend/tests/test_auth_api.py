import pytest

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.routes import auth as auth_routes
from app.db.session import get_db, get_engine
from app.main import app
from app.models.organization import Organization
from app.models.organization_storage import OrganizationStorage
from app.models.organization_usage import OrganizationUsage
from app.models.subscription import Subscription
from app.models.subscription_plan import SubscriptionPlan


@pytest.fixture
def registration_context():
    engine = get_engine()
    connection = engine.connect()
    transaction = connection.begin()

    db = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )

    previous_overrides = app.dependency_overrides.copy()

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            yield client, db
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
        db.close()
        transaction.rollback()
        connection.close()


def registration_payload(email="owner@example.com"):
    return {
        "organization_name": "Test Accounting Firm",
        "full_name": "Test Owner",
        "email": email,
        "password": "StrongTestPassword123!",
    }


def test_registration_creates_free_subscription_and_usage(
    registration_context,
):
    client, db = registration_context

    response = client.post(
        "/auth/register",
        json=registration_payload(),
    )

    print("STATUS:", response.status_code)
    print("BODY:", response.json())
    assert response.status_code == 201

    data = response.json()
    organization_id = data["organization_id"]

    subscription = (
        db.query(Subscription)
        .filter_by(organization_id=organization_id)
        .one()
    )

    usage = (
        db.query(OrganizationUsage)
        .filter_by(organization_id=organization_id)
        .one()
    )

    storage = (
        db.query(OrganizationStorage)
        .filter_by(organization_id=organization_id)
        .one()
    )

    plan = db.query(SubscriptionPlan).filter_by(
        id=subscription.plan_id
    ).one()

    assert plan.slug == "free"
    assert subscription.status == "active"
    assert subscription.billing_interval == "monthly"
    assert subscription.price_amount == 0
    assert subscription.current_period_end > subscription.current_period_start

    assert usage.ai_queries == 0
    assert usage.pages_processed == 0
    assert usage.documents_uploaded == 0
    assert usage.period_end > usage.period_start

    assert storage.used_bytes == 0


def test_registration_fails_when_free_plan_is_inactive(
    registration_context,
):
    client, db = registration_context

    free_plan = db.query(SubscriptionPlan).filter_by(
        slug="free"
    ).one()

    free_plan.is_active = False
    db.flush()

    response = client.post(
        "/auth/register",
        json=registration_payload("inactive@example.com"),
    )

    assert response.status_code == 503

    assert (
        db.query(Organization)
        .filter_by(name="Test Accounting Firm")
        .count()
        == 0
    )


def test_registration_rolls_back_if_owner_creation_fails(
    registration_context,
    monkeypatch,
):
    client, db = registration_context

    def failing_hash_password(password):
        raise RuntimeError("Simulated password hashing failure")

    monkeypatch.setattr(
        auth_routes,
        "hash_password",
        failing_hash_password,
    )

    with pytest.raises(RuntimeError):
        client.post(
            "/auth/register",
            json=registration_payload("rollback@example.com"),
        )

    assert (
        db.query(Organization)
        .filter_by(name="Test Accounting Firm")
        .count()
        == 0
    )

    assert db.query(Subscription).count() == 0
    assert db.query(OrganizationUsage).count() == 0
    assert db.query(OrganizationStorage).count() == 0


def test_two_organizations_receive_separate_subscriptions(
    registration_context,
):
    client, db = registration_context

    first = client.post(
        "/auth/register",
        json=registration_payload("first@example.com"),
    )

    second = client.post(
        "/auth/register",
        json=registration_payload("second@example.com"),
    )

    assert first.status_code == 201
    assert second.status_code == 201

    first_org_id = first.json()["organization_id"]
    second_org_id = second.json()["organization_id"]

    assert first_org_id != second_org_id

    first_subscription = (
        db.query(Subscription)
        .filter_by(organization_id=first_org_id)
        .one()
    )

    second_subscription = (
        db.query(Subscription)
        .filter_by(organization_id=second_org_id)
        .one()
    )

    assert first_subscription.id != second_subscription.id
    assert first_subscription.organization_id != second_subscription.organization_id

    assert (
        db.query(OrganizationUsage)
        .filter_by(organization_id=first_org_id)
        .count()
        == 1
    )

    assert (
        db.query(OrganizationUsage)
        .filter_by(organization_id=second_org_id)
        .count()
        == 1
    )
