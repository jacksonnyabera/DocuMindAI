import uuid
from unittest.mock import Mock
from datetime import datetime, timezone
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
from app.models.mpesa_transaction_status_check import MpesaTransactionStatusCheck
from app.models.mpesa_transaction_status_callback_inbox import (
    MpesaTransactionStatusCallbackInbox,
)
from app.services.mpesa_transaction_status_callback_inbox_service import (
    process_received_mpesa_transaction_status_callbacks,
)
from app.schemas.mpesa_callback import MpesaTransactionStatusResult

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

    organization = Organization(name="Transaction Status Test Company")
    db.add(organization)
    db.flush()

    plan = SubscriptionPlan(
        name="Transaction Status Test Plan",
        slug=f"transaction-status-{uuid.uuid4().hex}",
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
        full_name="Transaction Status Test Owner",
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

def create_status_check(db):
    organization = db_context_organization(db)

    payment = Payment(
        organization_id=organization.id,
        plan_id=db_context_plan(db).id,
        status="pending",
        provider="mpesa",
        billing_interval="monthly",
        currency="KES",
        amount=150000,
        idempotency_key=f"status-callback-{uuid.uuid4().hex}",
        checkout_request_id=f"checkout-{uuid.uuid4().hex}",
        merchant_request_id=f"merchant-{uuid.uuid4().hex}",
        provider_result_code=0,
        provider_result_description="STK payment successful.",
        provider_receipt_number="ABC123XYZ",
        callback_received_at=datetime.now(timezone.utc),
    )
    db.add(payment)
    db.flush()

    status_check =MpesaTransactionStatusCheck(
        payment_id=payment.id,
        transaction_id="ABC123XYZ",
        originator_conversation_id="originator-status-123",
        conversation_id="conversation-status-123",
        status="pending",
    )
    db.add(status_check)
    db.commit()

    return payment, status_check


def db_context_organization(db):
    from app.models.organization import Organization

    return db.query(Organization).first()


def db_context_plan(db):
    from app.models.subscription_plan import SubscriptionPlan

    return db.query(SubscriptionPlan).first()


def transaction_status_payload(
    *,
    result_code=0,
    result_description="The service request is processed successfully.",
    transaction_id="ABC123XYZ",
    originator_id="originator-status-123",
    conversation_id="conversation-status-123",
):
    result = {
        "ResultType": 0,
        "ResultCode": result_code,
        "ResultDesc": result_description,
        "OriginatorConversationID": originator_id,
        "ConversationID": conversation_id,
        "TransactionID": transaction_id,
    }

    if result_code == 0:
        result["ResultParameters"] = {
            "ResultParameter": [
                {"Key": "Amount", "Value": 1500},
                {"Key": "ReceiptNo", "Value": "ABC123XYZ"},
                {"Key": "TransactionStatus", "Value": "Completed"},
            ]
        }

    return {"Result": result}


@pytest.fixture
def transaction_status_context(payment_api_context):
    context = payment_api_context
    payment, status_check = create_status_check(context["db"])

    return {
        **context,
        "payment": payment,
        "status_check": status_check,
    }


def test_valid_transaction_status_callback_is_acknowledged(
    transaction_status_context,
):
    context = transaction_status_context

    response = context["client"].post(
        "/payments/mpesa/transaction-status/callback",
        json=transaction_status_payload(),
    )

    assert response.status_code == 200
    assert response.json() == {
        "ResultCode": 0,
        "ResultDesc": "Accepted",
    }

    context["db"].refresh(context["payment"])
    context["db"].refresh(context["status_check"])

    assert context["status_check"].status == "succeeded"
    assert context["status_check"].result_code == 0
    assert context["status_check"].returned_receipt_number == "ABC123XYZ"
    assert context["status_check"].returned_amount_kes == 1500

    assert context["payment"].status == "completed"
    assert context["payment"].subscription_id is not None


def test_unknown_conversation_ids_are_persisted_and_acknowledged(
    transaction_status_context,
):
    context = transaction_status_context

    response = context["client"].post(
        "/payments/mpesa/transaction-status/callback",
        json=transaction_status_payload(
            originator_id="unknown-originator",
        ),
    )

    assert response.status_code == 200
    assert response.json() == {
        "ResultCode": 0,
        "ResultDesc": "Accepted",
    }

    inbox_record = context["db"].query(
        MpesaTransactionStatusCallbackInbox
    ).one()

    assert inbox_record.originator_conversation_id == "unknown-originator"
    assert inbox_record.conversation_id == "conversation-status-123"
    assert inbox_record.transaction_id == "ABC123XYZ"
    assert inbox_record.status == "received"

    context["db"].refresh(context["status_check"])
    assert context["status_check"].status == "pending"
    assert context["payment"].status == "pending"


def test_mismatched_transaction_id_returns_400(
    transaction_status_context,
):
    context = transaction_status_context

    response = context["client"].post(
        "/payments/mpesa/transaction-status/callback",
        json=transaction_status_payload(
            transaction_id="WRONG123",
        ),
    )

    assert response.status_code == 400
    context["db"].refresh(context["status_check"])
    assert context["status_check"].status == "pending"


def test_conflicting_duplicate_callback_returns_409(
    transaction_status_context,
):
    context = transaction_status_context

    first = context["client"].post(
        "/payments/mpesa/transaction-status/callback",
        json=transaction_status_payload(),
    )

    conflicting = context["client"].post(
        "/payments/mpesa/transaction-status/callback",
        json=transaction_status_payload(
            result_description="Different callback description.",
        ),
    )

    assert first.status_code == 200
    assert conflicting.status_code == 409

    context["db"].refresh(context["payment"])
    context["db"].refresh(context["status_check"])

    assert context["status_check"].status == "succeeded"
    assert context["payment"].status == "completed"
    assert context["payment"].subscription_id is not None


def test_nonzero_provider_result_is_acknowledged_and_recorded(
    transaction_status_context,
):
    context = transaction_status_context

    response = context["client"].post(
        "/payments/mpesa/transaction-status/callback",
        json=transaction_status_payload(
            result_code=1032,
            result_description="Transaction status unavailable.",
        ),
    )

    assert response.status_code == 200
    assert response.json()["ResultCode"] == 0

    context["db"].refresh(context["status_check"])
    context["db"].refresh(context["payment"])

    assert context["status_check"].status == "failed"
    assert context["status_check"].result_code == 1032
    assert context["payment"].status == "pending"
    assert context["payment"].subscription_id is None


def test_identical_duplicate_callback_is_acknowledged(
    transaction_status_context,
):
    context = transaction_status_context

    first = context["client"].post(
        "/payments/mpesa/transaction-status/callback",
        json=transaction_status_payload(),
    )

    context["db"].refresh(context["status_check"])
    original_timestamp = context["status_check"].callback_received_at

    second = context["client"].post(
        "/payments/mpesa/transaction-status/callback",
        json=transaction_status_payload(),
    )

    context["db"].refresh(context["status_check"])

    assert first.status_code == 200
    assert second.status_code == 200
    assert context["status_check"].callback_received_at == original_timestamp

def test_transaction_status_request_requires_authentication(
    payment_api_context,
):
    context = payment_api_context

    app.dependency_overrides.pop(get_current_user, None)

    response = context["client"].post(
        f"/payments/{uuid.uuid4()}/mpesa/transaction-status",
    )

    assert response.status_code == 401

def test_transaction_status_request_cannot_access_another_organizations_payment(
    payment_api_context,
):
    context = payment_api_context
    db = context["db"]

    other_organization = Organization(
        name="Another Organization"
    )
    db.add(other_organization)
    db.flush()

    other_plan = SubscriptionPlan(
        name="Another Plan",
        slug=f"another-plan-{uuid.uuid4().hex}",
        currency="KES",
        monthly_price_amount=150000,
        annual_price_amount=150000,
        max_documents=100,
        max_storage_bytes=1024 * 1024,
        monthly_ai_queries=500,
        monthly_pages_processed=2000,
        is_active=True,
    )
    db.add(other_plan)
    db.flush()

    payment = Payment(
        organization_id=other_organization.id,
        plan_id=other_plan.id,
        status="pending",
        provider="mpesa",
        billing_interval="monthly",
        currency="KES",
        amount=150000,
        idempotency_key=f"other-org-{uuid.uuid4().hex}",
        checkout_request_id=f"checkout-{uuid.uuid4().hex}",
        merchant_request_id=f"merchant-{uuid.uuid4().hex}",
        provider_result_code=0,
        provider_result_description="STK payment successful.",
        provider_receipt_number="OTHER123",
        callback_received_at=datetime.now(timezone.utc),
    )
    db.add(payment)
    db.commit()

    response = context["client"].post(
        f"/payments/{payment.id}/mpesa/transaction-status",
    )

    assert response.status_code == 404

def test_recovery_processes_matching_received_callback(
    transaction_status_context,
):
    context = transaction_status_context
    callback = MpesaTransactionStatusResult.model_validate(
        transaction_status_payload()["Result"]
    )

    inbox_record = MpesaTransactionStatusCallbackInbox(
        originator_conversation_id=callback.originator_conversation_id,
        conversation_id=callback.conversation_id,
        transaction_id=callback.transaction_id,
        payload_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        payload=callback.model_dump(
            mode="json",
            by_alias=True,
            exclude_none=False,
        ),
        status="received",
    )
    context["db"].add(inbox_record)
    context["db"].commit()

    processed = process_received_mpesa_transaction_status_callbacks(
        context["db"]
    )

    context["db"].refresh(inbox_record)
    context["db"].refresh(context["status_check"])

    assert processed == 1
    assert inbox_record.status == "processed"
    assert inbox_record.processed_at is not None
    assert inbox_record.processing_error is None
    assert context["status_check"].status == "succeeded"


def test_recovery_keeps_unmatched_callback_received(
    transaction_status_context,
):
    context = transaction_status_context
    callback = MpesaTransactionStatusResult.model_validate(
        transaction_status_payload(
            originator_id="not-yet-available",
        )["Result"]
    )

    inbox_record = MpesaTransactionStatusCallbackInbox(
        originator_conversation_id=callback.originator_conversation_id,
        conversation_id=callback.conversation_id,
        transaction_id=callback.transaction_id,
        payload_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        payload=callback.model_dump(
            mode="json",
            by_alias=True,
            exclude_none=False,
        ),
        status="received",
    )
    context["db"].add(inbox_record)
    context["db"].commit()

    processed = process_received_mpesa_transaction_status_callbacks(
        context["db"]
    )

    context["db"].refresh(inbox_record)

    assert processed == 0
    assert inbox_record.status == "received"
    assert inbox_record.processed_at is None


def test_recovery_rejects_permanently_mismatched_callback(
    transaction_status_context,
):
    context = transaction_status_context
    callback = MpesaTransactionStatusResult.model_validate(
        transaction_status_payload(
            transaction_id="WRONG123",
        )["Result"]
    )

    inbox_record = MpesaTransactionStatusCallbackInbox(
        originator_conversation_id=callback.originator_conversation_id,
        conversation_id=callback.conversation_id,
        transaction_id=callback.transaction_id,
        payload_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        payload=callback.model_dump(
            mode="json",
            by_alias=True,
            exclude_none=False,
        ),
        status="received",
    )
    context["db"].add(inbox_record)
    context["db"].commit()

    processed = process_received_mpesa_transaction_status_callbacks(
        context["db"]
    )

    context["db"].refresh(inbox_record)
    context["db"].refresh(context["status_check"])

    assert processed == 0
    assert inbox_record.status == "rejected"
    assert inbox_record.processing_error
    assert inbox_record.processed_at is not None
    assert context["status_check"].status == "pending"
