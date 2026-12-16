import uuid
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.core.config import settings
from app.db.session import get_db, get_engine
from app.main import app
from app.models.organization import Organization
from app.models.payment import Payment
from app.models.subscription_plan import SubscriptionPlan
from app.models.user import User
from app.services.mpesa_stk import MpesaSTKResult
from datetime import datetime, timedelta, timezone
from app.models.invoice import Invoice
from app.core.security import create_access_token

@pytest.fixture
def payment_api_context(monkeypatch):
    monkeypatch.setattr(settings, "mpesa_enabled", True)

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
        annual_price_amount=150000,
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

    oauth_client = Mock()
    stk_client = Mock()
    stk_client.initiate_stk_push.return_value = MpesaSTKResult(
        merchant_request_id="merchant-test-123",
        checkout_request_id="checkout-test-456",
        response_code="0",
        response_description="Accepted",
        customer_message="Request accepted",
    )

    monkeypatch.setattr(
        "app.api.routes.payments._create_stk_client",
        lambda: (oauth_client, stk_client),
    )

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
        "oauth_client": oauth_client,
        "stk_client": stk_client,
    }

    app.dependency_overrides.clear()
    db.close()
    transaction.rollback()
    connection.close()


def initiate(
    client,
    plan_id,
    key="payment-api-key-001",
    interval="monthly",
    phone="0712345678",
):
    return client.post(
        "/payments/initiate",
        headers={"Idempotency-Key": key},
        json={
            "plan_id": str(plan_id),
            "billing_interval": interval,
            "phone_number": phone,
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
    assert data["checkout_request_id"] == "checkout-test-456"
    assert data["merchant_request_id"] == "merchant-test-123"

    payment = context["db"].query(Payment).filter_by(
        id=data["id"]
    ).one()

    assert payment.organization_id == context["organization"].id
    assert payment.subscription_id is None
    assert payment.status == "pending"

    context["stk_client"].initiate_stk_push.assert_called_once_with(
        phone_number="254712345678",
        amount=150000 // 100,
        account_reference=f"DM{payment.id.hex[:10].upper()}",
        transaction_description="Subscription",
    )


def test_owner_can_initiate_annual_payment(payment_api_context):
    context = payment_api_context

    response = initiate(
        context["client"],
        context["plan"].id,
        key="annual-payment-key",
        interval="annual",
    )

    assert response.status_code == 201
    assert response.json()["amount"] == 150000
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
    context["stk_client"].initiate_stk_push.assert_not_called()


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
    assert (
        first_response.json()["checkout_request_id"]
        == second_response.json()["checkout_request_id"]
    )

    assert context["db"].query(Payment).count() == 1
    context["stk_client"].initiate_stk_push.assert_called_once()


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
    context["stk_client"].initiate_stk_push.assert_called_once()


def test_missing_idempotency_key_returns_422(payment_api_context):
    context = payment_api_context

    response = context["client"].post(
        "/payments/initiate",
        json={
            "plan_id": str(context["plan"].id),
            "billing_interval": "monthly",
            "phone_number": "0712345678",
        },
    )

    assert response.status_code == 422
    assert context["db"].query(Payment).count() == 0


@pytest.mark.parametrize(
    "phone",
    [
        "",
        "123456789",
        "070000000",
        "+1 555 123 4567",
    ],
)
def test_invalid_phone_number_returns_422(payment_api_context, phone):
    context = payment_api_context

    response = initiate(
        context["client"],
        context["plan"].id,
        phone=phone,
    )

    assert response.status_code == 422
    assert context["db"].query(Payment).count() == 0
    context["stk_client"].initiate_stk_push.assert_not_called()


def test_provider_uncertain_outcome_returns_503_and_keeps_payment_pending(
    payment_api_context,
):
    context = payment_api_context
    context["stk_client"].initiate_stk_push.side_effect = (
        __import__(
            "app.services.mpesa_stk",
            fromlist=["MpesaSTKProviderError"],
        ).MpesaSTKProviderError("Provider timeout")
    )

    response = initiate(
        context["client"],
        context["plan"].id,
        key="uncertain-payment-key",
    )

    assert response.status_code == 503
    data = response.json()["detail"]
    assert data["status"] == "pending"
    assert data["payment_id"]

    payment = context["db"].query(Payment).filter_by(
        id=uuid.UUID(data["payment_id"])
    ).one()

    assert payment.status == "pending"
    assert payment.failure_reason is not None


def test_uncertain_payment_is_not_submitted_again(payment_api_context):
    context = payment_api_context
    context["stk_client"].initiate_stk_push.side_effect = (
        __import__(
            "app.services.mpesa_stk",
            fromlist=["MpesaSTKProviderError"],
        ).MpesaSTKProviderError("Provider timeout")
    )

    first_response = initiate(
        context["client"],
        context["plan"].id,
        key="uncertain-repeat-key",
    )

    second_response = initiate(
        context["client"],
        context["plan"].id,
        key="uncertain-repeat-key",
    )

    assert first_response.status_code == 503
    assert second_response.status_code == 409
    context["stk_client"].initiate_stk_push.assert_called_once()


def test_disabled_mpesa_returns_503(payment_api_context, monkeypatch):
    context = payment_api_context
    monkeypatch.setattr(settings, "mpesa_enabled", False)

    response = initiate(
        context["client"],
        context["plan"].id,
    )

    assert response.status_code == 503
    assert context["db"].query(Payment).count() == 0
    context["stk_client"].initiate_stk_push.assert_not_called()


def test_unauthenticated_user_cannot_initiate_payment():
    client = TestClient(app)

    response = client.post(
        "/payments/initiate",
        headers={"Idempotency-Key": "unauthenticated-key"},
        json={
            "plan_id": str(uuid.uuid4()),
            "billing_interval": "monthly",
            "phone_number": "0712345678",
        },
    )

    assert response.status_code == 401

def create_callback_payment(db):
    payment = Payment(
        organization_id=db.query(Organization).first().id,
        plan_id=db.query(SubscriptionPlan).first().id,
        status="pending",
        provider="mpesa",
        billing_interval="monthly",
        currency="KES",
        amount=150000,
        idempotency_key=f"callback-{uuid.uuid4().hex}",
        checkout_request_id="callback-checkout-123",
        merchant_request_id="callback-merchant-123",
    )
    db.add(payment)
    db.commit()
    return payment


def callback_payload(
    amount=1500,
    receipt="ABC123XYZ",
    result_code=0,
    result_description="The service request is processed successfully.",
):
    callback = {
        "MerchantRequestID": "callback-merchant-123",
        "CheckoutRequestID": "callback-checkout-123",
        "ResultCode": result_code,
        "ResultDesc": result_description,
    }

    if result_code == 0:
        callback["CallbackMetadata"] = {
            "Item": [
                {"Name": "Amount", "Value": amount},
                {"Name": "MpesaReceiptNumber", "Value": receipt},
            ]
        }

    return {"Body": {"stkCallback": callback}}


def test_public_callback_records_success_without_authentication(
    payment_api_context,
):
    context = payment_api_context
    payment = create_callback_payment(context["db"])

    response = context["client"].post(
        "/payments/mpesa/callback",
        json=callback_payload(),
    )

    assert response.status_code == 200
    assert response.json() == {
        "ResultCode": 0,
        "ResultDesc": "Accepted",
    }

    context["db"].refresh(payment)

    assert payment.provider_result_code == 0
    assert payment.provider_receipt_number == "ABC123XYZ"
    assert payment.callback_received_at is not None
    assert payment.status == "pending"
    assert payment.subscription_id is None


def test_public_callback_accepts_duplicate_callback(
    payment_api_context,
):
    context = payment_api_context
    payment = create_callback_payment(context["db"])

    first = context["client"].post(
        "/payments/mpesa/callback",
        json=callback_payload(),
    )
    context["db"].refresh(payment)
    original_timestamp = payment.callback_received_at

    second = context["client"].post(
        "/payments/mpesa/callback",
        json=callback_payload(),
    )

    context["db"].refresh(payment)

    assert first.status_code == 200
    assert second.status_code == 200
    assert payment.callback_received_at == original_timestamp


def test_public_callback_rejects_unknown_checkout_request(
    payment_api_context,
):
    context = payment_api_context

    payload = callback_payload()
    payload["Body"]["stkCallback"]["CheckoutRequestID"] = "unknown-checkout"

    response = context["client"].post(
        "/payments/mpesa/callback",
        json=payload,
    )

    assert response.status_code == 404


def test_public_callback_rejects_amount_mismatch(
    payment_api_context,
):
    context = payment_api_context
    payment = create_callback_payment(context["db"])

    response = context["client"].post(
        "/payments/mpesa/callback",
        json=callback_payload(amount=1499),
    )

    context["db"].refresh(payment)

    assert response.status_code == 400
    assert payment.provider_result_code is None
    assert payment.status == "pending"


def test_public_callback_rejects_conflicting_callback(
    payment_api_context,
):
    context = payment_api_context
    payment = create_callback_payment(context["db"])

    first = context["client"].post(
        "/payments/mpesa/callback",
        json=callback_payload(),
    )

    conflicting = context["client"].post(
        "/payments/mpesa/callback",
        json=callback_payload(
            receipt="DIFFERENT123",
        ),
    )

    context["db"].refresh(payment)

    assert first.status_code == 200
    assert conflicting.status_code == 409
    assert payment.provider_receipt_number == "ABC123XYZ"
    assert payment.status == "pending"

def create_history_payment(context, *, status="pending", key=None):
    db = context["db"]

    payment = Payment(
        organization_id=context["organization"].id,
        plan_id=context["plan"].id,
        status=status,
        provider="mpesa",
        billing_interval="monthly",
        currency="KES",
        amount=150000,
        idempotency_key=key or f"history-{uuid.uuid4().hex}",
        provider_reference="ABC123XYZ" if status == "completed" else None,
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment

def create_completed_payment_with_invoice(context):
    from datetime import datetime, timedelta, timezone
    import uuid

    payment = create_history_payment(context, status="completed")

    now = datetime.now(timezone.utc)

    invoice = Invoice(
        organization_id=context["organization"].id,
        payment_id=payment.id,
        invoice_number=f"INV-{uuid.uuid4().hex[:12].upper()}",
        plan_name=context["plan"].name,
        billing_interval="monthly",
        currency="KES",
        amount=payment.amount,
        billing_period_start=now,
        billing_period_end=now + timedelta(days=30),
        payment_reference="ABC123XYZ",
    )

    context["db"].add(invoice)
    context["db"].commit()
    context["db"].refresh(invoice)

    return payment, invoice

def test_owner_can_view_payment_history(payment_api_context):
    context = payment_api_context
    first = create_history_payment(context, key="history-first")
    second = create_history_payment(context, key="history-second")

    response = context["client"].get("/payments/history")

    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 2
    assert data["limit"] == 20
    assert data["offset"] == 0
    assert {item["id"] for item in data["items"]} == {
        str(first.id),
        str(second.id),
    }


def test_payment_history_supports_pagination(payment_api_context):
    context = payment_api_context

    for index in range(3):
        create_history_payment(context, key=f"page-{index}")

    response = context["client"].get(
        "/payments/history?limit=2&offset=1"
    )

    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 3
    assert data["limit"] == 2
    assert data["offset"] == 1
    assert len(data["items"]) == 2


def test_payment_history_rejects_member(payment_api_context):
    context = payment_api_context
    context["user"].role = "member"
    context["db"].commit()

    response = context["client"].get("/payments/history")

    assert response.status_code == 403


def test_owner_can_view_payment_details(payment_api_context):
    context = payment_api_context
    payment = create_history_payment(context, status="completed")

    response = context["client"].get(f"/payments/{payment.id}")

    assert response.status_code == 200
    data = response.json()

    assert data["id"] == str(payment.id)
    assert data["status"] == "completed"
    assert data["provider"] == "mpesa"
    assert data["subscription_id"] is None


def test_payment_details_hide_other_organizations(payment_api_context):
    context = payment_api_context
    payment = create_history_payment(context)

    other_organization = Organization(name="Another Organization")
    context["db"].add(other_organization)
    context["db"].flush()

    other_payment = Payment(
        organization_id=other_organization.id,
        plan_id=context["plan"].id,
        status="pending",
        provider="mpesa",
        billing_interval="monthly",
        currency="KES",
        amount=150000,
        idempotency_key=f"other-{uuid.uuid4().hex}",
    )
    context["db"].add(other_payment)
    context["db"].commit()

    response = context["client"].get(
        f"/payments/{other_payment.id}"
    )

    assert response.status_code == 404


def test_owner_can_retrieve_invoice(payment_api_context):
    context = payment_api_context
    db = context["db"]

    payment = create_history_payment(context, status="completed")
    period_start = datetime.now(timezone.utc)
    period_end = period_start + timedelta(days=30)

    invoice = Invoice(
        organization_id=context["organization"].id,
        payment_id=payment.id,
        invoice_number=f"INV-{uuid.uuid4().hex[:12].upper()}",
        plan_name=context["plan"].name,
        billing_interval="monthly",
        currency="KES",
        amount=payment.amount,
        billing_period_start=period_start,
        billing_period_end=period_end,
        payment_reference="ABC123XYZ",
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)

    response = context["client"].get(
        f"/payments/{payment.id}/invoice"
    )

    assert response.status_code == 200
    data = response.json()

    assert data["id"] == str(invoice.id)
    assert data["payment_id"] == str(payment.id)
    assert data["invoice_number"] == invoice.invoice_number
    assert data["amount"] == 150000
    assert data["currency"] == "KES"


def test_pending_payment_cannot_retrieve_invoice(payment_api_context):
    context = payment_api_context
    payment = create_history_payment(context, status="pending")

    response = context["client"].get(
        f"/payments/{payment.id}/invoice"
    )

    assert response.status_code == 409


def test_completed_payment_without_invoice_returns_404(payment_api_context):
    context = payment_api_context
    payment = create_history_payment(context, status="completed")

    response = context["client"].get(
        f"/payments/{payment.id}/invoice"
    )

    assert response.status_code == 404


def test_invoice_access_rejects_member(payment_api_context):
    context = payment_api_context
    payment = create_history_payment(context, status="completed")

    context["user"].role = "member"
    context["db"].commit()

    response = context["client"].get(
        f"/payments/{payment.id}/invoice"
    )

    assert response.status_code == 403

def test_owner_cannot_retrieve_another_organizations_invoice(
    payment_api_context,
):
    context = payment_api_context
    db = context["db"]

    payment, invoice = create_completed_payment_with_invoice(context)

    other_org = Organization(
        name="Other Organization",
       
    )
    db.add(other_org)
    db.flush()

    other_owner = User(
        email="other-owner@example.com",
        full_name="Other Organization Owner",
        password_hash="test-password-hash",
        role="owner",
        organization_id=other_org.id,
    )
    db.add(other_owner)
    db.commit()

    # Authenticate as the owner of the other organization.
    context["client"].headers.update(
        {"Authorization": f"Bearer {create_access_token(other_owner)}"}
    )

    response = context["client"].get(
        f"/payments/{payment.id}/invoice"
    )

    assert response.status_code == 404