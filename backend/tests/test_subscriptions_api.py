
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.db.session import get_db, get_engine
from app.main import app
from app.models.document import Document
from app.models.organization import Organization
from app.models.organization_storage import OrganizationStorage
from app.models.organization_usage import OrganizationUsage
from app.models.subscription import Subscription
from app.models.subscription_plan import SubscriptionPlan
from app.models.user import User


@pytest.fixture
def subscription_api_context():
    engine = get_engine()
    connection = engine.connect()
    transaction = connection.begin()

    db = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )

    organization = Organization(name="Subscription API Test Company")
    db.add(organization)
    db.flush()

    plan = (
        db.query(SubscriptionPlan)
        .filter(SubscriptionPlan.slug == "free")
        .first()
    )

    if plan is None:
        plan = SubscriptionPlan(
            name="Free",
            slug="free",
            currency="KES",
            monthly_price_amount=0,
            annual_price_amount=0,
            max_documents=50,
            max_storage_bytes=524288000,
            monthly_ai_queries=100,
            monthly_pages_processed=500,
            is_active=True,
        )
        db.add(plan)
        db.flush()

    now = datetime.now(timezone.utc)

    subscription = Subscription(
        organization_id=organization.id,
        plan_id=plan.id,
        status="active",
        billing_interval="monthly",
        currency="KES",
        price_amount=0,
        current_period_start=now,
        current_period_end=now + timedelta(days=30),
        started_at=now,
    )

    usage = OrganizationUsage(
        organization_id=organization.id,
        period_start=now.date(),
        period_end=(now + timedelta(days=30)).date(),
        ai_queries=12,
        pages_processed=45,
        documents_uploaded=2,
        storage_bytes_uploaded=1024,
    )

    storage = OrganizationStorage(
        organization_id=organization.id,
        used_bytes=2048,
    )

    user = User(
        organization_id=organization.id,
        email=f"{uuid.uuid4()}@example.com",
        full_name="Subscription API Test User",
        password_hash="test-password",
        role="owner",
    )

    db.add_all([subscription, usage, storage, user])
    db.commit()

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: user

    client = TestClient(app)

    yield {
        "client": client,
        "db": db,
        "user": user,
        "organization": organization,
        "plan": plan,
        "subscription": subscription,
        "usage": usage,
        "storage": storage,
    }

    app.dependency_overrides.clear()
    db.close()
    transaction.rollback()
    connection.close()


def test_get_current_subscription(subscription_api_context):
    client = subscription_api_context["client"]
    subscription = subscription_api_context["subscription"]

    response = client.get("/subscriptions/current")

    assert response.status_code == 200

    data = response.json()

    assert data["id"] == str(subscription.id)
    assert data["status"] == "active"
    assert data["billing_interval"] == "monthly"
    assert data["currency"] == "KES"
    assert data["cancel_at_period_end"] is False
    assert data["plan"]["slug"] == "free"
    assert data["plan"]["max_documents"] == 50
    assert data["plan"]["monthly_ai_queries"] == 100


def test_get_subscription_usage(subscription_api_context):
    client = subscription_api_context["client"]
    usage = subscription_api_context["usage"]

    response = client.get("/subscriptions/usage")

    assert response.status_code == 200

    data = response.json()

    assert data["ai_queries"] == 12
    assert data["monthly_ai_queries_limit"] == 100

    assert data["pages_processed"] == 45
    assert data["monthly_pages_processed_limit"] == 500

    assert data["documents_count"] == 0
    assert data["max_documents_limit"] == 50

    assert data["storage_used_bytes"] == 2048
    assert data["max_storage_bytes_limit"] == 524288000

    assert data["period_start"] == usage.period_start.isoformat()
    assert data["period_end"] == usage.period_end.isoformat()


def test_subscription_usage_counts_only_current_organization_documents(
    subscription_api_context,
):
    db = subscription_api_context["db"]
    user = subscription_api_context["user"]

    own_document = Document(
        organization_id=user.organization_id,
        uploaded_by=user.id,
        filename="company-policy.pdf",
        file_type="application/pdf",
        storage_path="/private/company-policy.pdf",
        status="ready",
        total_pages=2,
        total_chunks=4,
    )

    other_organization = Organization(name="Another Organization")
    db.add(other_organization)
    db.flush()

    other_user = User(
        organization_id=other_organization.id,
        email=f"{uuid.uuid4()}@example.com",
        full_name="Other Organization User",
        password_hash="test-password",
        role="owner",
    )
    db.add(other_user)
    db.flush()

    other_document = Document(
        organization_id=other_organization.id,
        uploaded_by=other_user.id,
        filename="private-policy.pdf",
        file_type="application/pdf",
        storage_path="/private/private-policy.pdf",
        status="ready",
        total_pages=3,
        total_chunks=5,
    )

    db.add_all([own_document, other_document])
    db.commit()

    response = subscription_api_context["client"].get(
        "/subscriptions/usage"
    )

    assert response.status_code == 200
    assert response.json()["documents_count"] == 1


def test_current_subscription_rejects_missing_subscription(
    subscription_api_context,
):
    db = subscription_api_context["db"]
    subscription = subscription_api_context["subscription"]

    db.delete(subscription)
    db.commit()

    response = subscription_api_context["client"].get(
        "/subscriptions/current"
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "An active subscription is not available."
    )


def test_subscription_usage_rejects_missing_subscription(
    subscription_api_context,
):
    db = subscription_api_context["db"]
    subscription = subscription_api_context["subscription"]

    db.delete(subscription)
    db.commit()

    response = subscription_api_context["client"].get(
        "/subscriptions/usage"
    )

    assert response.status_code == 403


def test_subscription_routes_require_authentication():
    client = TestClient(app)

    current_response = client.get("/subscriptions/current")
    usage_response = client.get("/subscriptions/usage")

    assert current_response.status_code == 401
    assert usage_response.status_code == 401

def test_owner_can_cancel_subscription_at_period_end(
    subscription_api_context,
):
    client = subscription_api_context["client"]
    subscription = subscription_api_context["subscription"]

    original_period_end = subscription.current_period_end

    response = client.post("/subscriptions/cancel")

    assert response.status_code == 200

    data = response.json()

    assert data["cancel_at_period_end"] is True
    assert data["status"] == "active"
    returned_period_end = datetime.fromisoformat(
        data["current_period_end"].replace("Z", "+00:00")
    )

    assert returned_period_end == original_period_end

    subscription_api_context["db"].refresh(subscription)

    assert subscription.cancel_at_period_end is True
    assert subscription.status == "active"
    assert subscription.ended_at is None


def test_member_cannot_cancel_subscription(
    subscription_api_context,
):
    user = subscription_api_context["user"]
    subscription = subscription_api_context["subscription"]

    user.role = "member"
    subscription_api_context["db"].commit()

    response = subscription_api_context["client"].post(
        "/subscriptions/cancel"
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "Only organization owners can cancel subscriptions."
    )

    subscription_api_context["db"].refresh(subscription)
    assert subscription.cancel_at_period_end is False


def test_repeated_cancellation_is_idempotent(
    subscription_api_context,
):
    client = subscription_api_context["client"]

    first_response = client.post("/subscriptions/cancel")
    second_response = client.post("/subscriptions/cancel")

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert first_response.json()["cancel_at_period_end"] is True
    assert second_response.json()["cancel_at_period_end"] is True


def test_cancellation_rejects_missing_subscription(
    subscription_api_context,
):
    db = subscription_api_context["db"]
    subscription = subscription_api_context["subscription"]

    db.delete(subscription)
    db.commit()

    response = subscription_api_context["client"].post(
        "/subscriptions/cancel"
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "An active subscription is not available."
    )
