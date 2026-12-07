
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.db.session import get_db, get_engine
from app.main import app
from app.models.organization import Organization
from app.models.payment import Payment
from app.models.subscription_plan import SubscriptionPlan
from app.models.user import User


@pytest.fixture
def payment_api_context():
    engine = get_engine()
    connection = engine.connect()
    transaction = connection.begin()

    db = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )

    organization = Organization(name="Payment API Test Company")
    db.add(organization)
    db.flush()

    plan = SubscriptionPlan(
        name="Payment API Test Plan",
        slug=f"payment-api-{uuid.uuid4().hex}",
        currency="KES",
        monthly_price_amount=150000,
        annual_price_amount=1500000,
        max_documents=100,
        max_storage_bytes=1024 * 1024,
        monthly_ai_queries=500,
        monthly_pages_processed=2000,
        is_active=True,
    )

    user = User(
        organization_id=organization.id,
        email=f"{uuid.uuid4()}@example.com",
        full_name="Payment API Test Owner",
        password_hash="test-password",
        role="owner",
    )

    db.add_all([plan, user])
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
    }

    app.dependency_overrides.clear()
    db.close()
    transaction.rollback()
    connection.close()


def initiate(client, plan_id, key="payment-api-key-001", interval="monthly"):
    return client.post(
        "/payments/initiate",
        headers={"Idempotency-Key": key},
        json={
            "plan_id": str(plan_id),
            "billing_interval": interval,
        },
    )


def test_owner_can_initiate_monthly_payment(payment_api_context):
    context = payment_api_context

    response = initiate(
        context["client"],
        context["plan"].id,
    )

    assert response.status_code == 201

    data = response.json()

    assert data["plan_id"] == str(context["plan"].id)
    assert data["status"] == "pending"
    assert data["provider"] == "mpesa"
    assert data["billing_interval"] == "monthly"
    assert data["currency"] == "KES"
    assert data["amount"] == 150000

    payment = context["db"].query(Payment).filter_by(
        id=data["id"]
    ).one()

    assert payment.organization_id == context["organization"].id
    assert payment.subscription_id is None
    assert payment.status == "pending"


def test_owner_can_initiate_annual_payment(payment_api_context):
    context = payment_api_context

    response = initiate(
        context["client"],
        context["plan"].id,
        key="annual-payment-key",
        interval="annual",
    )

    assert response.status_code == 201
    assert response.json()["amount"] == 1500000
    assert response.json()["billing_interval"] == "annual"


def test_member_cannot_initiate_payment(payment_api_context):
    context = payment_api_context
    context["user"].role = "member"
    context["db"].commit()

    response = initiate(
        context["client"],
        context["plan"].id,
    )

    assert response.status_code == 403
    assert context["db"].query(Payment).count() == 0


def test_missing_plan_returns_404(payment_api_context):
    context = payment_api_context

    response = initiate(
        context["client"],
        uuid.uuid4(),
    )

    assert response.status_code == 404
    assert context["db"].query(Payment).count() == 0


def test_inactive_plan_returns_404(payment_api_context):
    context = payment_api_context

    context["plan"].is_active = False
    context["db"].commit()

    response = initiate(
        context["client"],
        context["plan"].id,
    )

    assert response.status_code == 404
    assert context["db"].query(Payment).count() == 0


def test_free_plan_cannot_initiate_payment(payment_api_context):
    context = payment_api_context

    context["plan"].monthly_price_amount = 0
    context["db"].commit()

    response = initiate(
        context["client"],
        context["plan"].id,
    )

    assert response.status_code == 422
    assert context["db"].query(Payment).count() == 0


def test_repeated_request_returns_existing_payment(payment_api_context):
    context = payment_api_context
    client = context["client"]
    plan_id = context["plan"].id

    first_response = initiate(client, plan_id)
    second_response = initiate(client, plan_id)

    assert first_response.status_code == 201
    assert second_response.status_code == 201

    assert first_response.json()["id"] == second_response.json()["id"]

    assert context["db"].query(Payment).count() == 1


def test_reusing_key_for_another_plan_returns_409(payment_api_context):
    context = payment_api_context
    db = context["db"]

    first_response = initiate(
        context["client"],
        context["plan"].id,
        key="reused-payment-key",
    )

    another_plan = SubscriptionPlan(
        name="Another Payment Plan",
        slug=f"another-payment-{uuid.uuid4().hex}",
        currency="KES",
        monthly_price_amount=250000,
        annual_price_amount=2500000,
        max_documents=200,
        max_storage_bytes=2048 * 1024,
        monthly_ai_queries=1000,
        monthly_pages_processed=4000,
        is_active=True,
    )

    db.add(another_plan)
    db.commit()

    second_response = initiate(
        context["client"],
        another_plan.id,
        key="reused-payment-key",
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409

    assert db.query(Payment).count() == 1


def test_missing_idempotency_key_returns_422(payment_api_context):
    context = payment_api_context

    response = context["client"].post(
        "/payments/initiate",
        json={
            "plan_id": str(context["plan"].id),
            "billing_interval": "monthly",
        },
    )

    assert response.status_code == 422
    assert context["db"].query(Payment).count() == 0


def test_unauthenticated_user_cannot_initiate_payment():
    client = TestClient(app)

    response = client.post(
        "/payments/initiate",
        headers={"Idempotency-Key": "unauthenticated-key"},
        json={
            "plan_id": str(uuid.uuid4()),
            "billing_interval": "monthly",
        },
    )

    assert response.status_code == 401
