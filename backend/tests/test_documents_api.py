import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.core.config import settings
from app.db.session import get_db, get_engine
from app.main import app
from app.models.organization import Organization
from app.models.user import User
from app.models.document_chunk import DocumentChunk
from datetime import datetime, timedelta, timezone

from app.models.organization_storage import OrganizationStorage
from app.models.subscription import Subscription
from app.models.subscription_plan import SubscriptionPlan

@pytest.fixture
def api_context(tmp_path, monkeypatch):
    """Create an isolated API test environment using PostgreSQL."""

    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(settings, "max_upload_size", 1024)

    engine = get_engine()
    connection = engine.connect()
    transaction = connection.begin()

    db = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )

    organization = Organization(name="API Test Company")
    db.add(organization)
    db.flush()

    user = User(
        organization_id=organization.id,
        email=f"{uuid.uuid4()}@example.com",
        full_name="API Test User",
        password_hash="test-password-hash",
        role="member",
    )
    db.add(user)
    db.flush()

    free_plan = (
        db.query(SubscriptionPlan)
        .filter(SubscriptionPlan.slug == "free")
        .one()
    )

    now = datetime.now(timezone.utc)

    subscription = Subscription(
        organization_id=organization.id,
        plan_id=free_plan.id,
        status="active",
        billing_interval="monthly",
        currency=free_plan.currency,
        price_amount=free_plan.monthly_price_amount,
        current_period_start=now,
        current_period_end=now + timedelta(days=30),
    )

    storage = OrganizationStorage(
        organization_id=organization.id,
        used_bytes=0,
    )

    db.add_all([subscription, storage])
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
        "storage_dir": Path(tmp_path),
    }

    app.dependency_overrides.clear()
    db.close()
    transaction.rollback()
    connection.close()


def test_upload_valid_pdf(api_context):
    client = api_context["client"]

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "company-policy.pdf",
                b"%PDF-1.4\nExample PDF content",
                "application/pdf",
            )
        },
    )

    assert response.status_code == 201
    assert response.json()["filename"] == "company-policy.pdf"
    assert response.json()["status"] == "pending"

    saved_files = list(
        api_context["storage_dir"].rglob("*.pdf")
    )

    assert len(saved_files) == 1
    assert saved_files[0].read_bytes().startswith(b"%PDF-")

def test_upload_increments_organization_storage(api_context):
    db = api_context["db"]
    client = api_context["client"]

    pdf_content = b"%PDF-1.4 storage-accounting-test"

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "storage-test.pdf",
                pdf_content,
                "application/pdf",
            )
        },
    )

    assert response.status_code == 201

    storage = (
        db.query(OrganizationStorage)
        .filter(
            OrganizationStorage.organization_id
            == api_context["user"].organization_id
        )
        .one()
    )

    assert storage.used_bytes == len(pdf_content)

    document = (
        db.query(Document)
        .filter(Document.id == uuid.UUID(response.json()["id"]))
        .one()
    )

    assert document.file_size_bytes == len(pdf_content)


def test_upload_rejects_when_document_quota_is_reached(api_context):
    db = api_context["db"]
    client = api_context["client"]

    plan = (
        db.query(SubscriptionPlan)
        .filter(SubscriptionPlan.slug == "free")
        .one()
    )
    plan.max_documents = 0
    db.flush()

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "quota-test.pdf",
                b"%PDF-1.4 document-limit-test",
                "application/pdf",
            )
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "Your plan's document limit has been reached."
    )

    assert (
        db.query(Document)
        .filter(
            Document.organization_id == api_context["user"].organization_id
        )
        .count()
        == 0
    )


def test_upload_rejects_when_storage_quota_is_exceeded(api_context):
    db = api_context["db"]
    client = api_context["client"]

    plan = (
        db.query(SubscriptionPlan)
        .filter(SubscriptionPlan.slug == "free")
        .one()
    )
    plan.max_storage_bytes = 10
    db.flush()

    pdf_content = b"%PDF-1.4 storage-limit-test"

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "storage-limit.pdf",
                pdf_content,
                "application/pdf",
            )
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "Your plan's storage limit has been reached."
    )

    storage = (
        db.query(OrganizationStorage)
        .filter(
            OrganizationStorage.organization_id
            == api_context["user"].organization_id
        )
        .one()
    )

    assert storage.used_bytes == 0

    assert (
        db.query(Document)
        .filter(
            Document.organization_id == api_context["user"].organization_id
        )
        .count()
        == 0
    )


def test_upload_rejects_invalid_pdf_signature(api_context):
    client = api_context["client"]

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "fake.pdf",
                b"This is not a PDF",
                "application/pdf",
            )
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid PDF file signature."

    saved_files = list(
        api_context["storage_dir"].rglob("*.pdf")
    )

    assert saved_files == []


def test_upload_rejects_non_pdf_content_type(api_context):
    client = api_context["client"]

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "document.txt",
                b"Some text",
                "text/plain",
            )
        },
    )

    assert response.status_code == 415


def test_upload_rejects_file_over_size_limit(api_context):
    client = api_context["client"]

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "large.pdf",
                b"%PDF-1.4\n" + (b"A" * 2048),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 413

    saved_files = list(
        api_context["storage_dir"].rglob("*.pdf")
    )

    assert saved_files == []

# Document library API tests

from app.models.document import Document
from app.models.document_job import DocumentJob


def _create_test_document(db, organization_id, user_id, filename):
    document = Document(
        organization_id=organization_id,
        uploaded_by=user_id,
        filename=filename,
        file_type="application/pdf",
        storage_path=f"/private/test/{uuid.uuid4()}.pdf",
        status="pending",
        total_pages=0,
        total_chunks=0,
    )
    db.add(document)
    db.flush()

    job = DocumentJob(
        organization_id=organization_id,
        document_id=document.id,
        status="pending",
        attempts=0,
        max_attempts=3,
    )
    db.add(job)
    db.commit()
    db.refresh(document)

    return document


def test_list_documents_returns_only_current_organization(api_context):
    db = api_context["db"]
    user = api_context["user"]

    own_document = _create_test_document(
        db, user.organization_id, user.id, "my-policy.pdf"
    )

    other_organization = Organization(name="Another Test Company")
    db.add(other_organization)
    db.flush()

    other_user = User(
        organization_id=other_organization.id,
        email=f"{uuid.uuid4()}@example.com",
        full_name="Other Organization User",
        password_hash="test-password-hash",
        role="member",
    )
    db.add(other_user)
    db.flush()

    _create_test_document(
        db,
        other_organization.id,
        other_user.id,
        "private-document.pdf",
    )

    response = api_context["client"].get("/documents")

    assert response.status_code == 200
    results = response.json()

    assert len(results) == 1
    assert results[0]["id"] == str(own_document.id)
    assert results[0]["filename"] == "my-policy.pdf"
    assert results[0]["job_status"] == "pending"
    assert "storage_path" not in results[0]
    assert "last_error" not in results[0]


def test_get_document_returns_document_for_current_organization(api_context):
    db = api_context["db"]
    user = api_context["user"]

    document = _create_test_document(
        db, user.organization_id, user.id, "employee-handbook.pdf"
    )

    response = api_context["client"].get(
        f"/documents/{document.id}"
    )

    assert response.status_code == 200
    result = response.json()

    assert result["id"] == str(document.id)
    assert result["filename"] == "employee-handbook.pdf"
    assert result["job_status"] == "pending"
    assert result["job_attempts"] == 0
    assert result["job_max_attempts"] == 3


def test_get_document_hides_other_organization_document(api_context):
    db = api_context["db"]

    other_organization = Organization(name="Private Organization")
    db.add(other_organization)
    db.flush()

    other_user = User(
        organization_id=other_organization.id,
        email=f"{uuid.uuid4()}@example.com",
        full_name="Private User",
        password_hash="test-password-hash",
        role="member",
    )
    db.add(other_user)
    db.flush()

    document = _create_test_document(
        db,
        other_organization.id,
        other_user.id,
        "private.pdf",
    )

    response = api_context["client"].get(
        f"/documents/{document.id}"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Document not found."


def test_get_document_returns_404_for_unknown_document(api_context):
    unknown_id = uuid.uuid4()

    response = api_context["client"].get(
        f"/documents/{unknown_id}"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Document not found."


def test_list_documents_supports_pagination(api_context):
    db = api_context["db"]
    user = api_context["user"]

    for index in range(3):
        _create_test_document(
            db,
            user.organization_id,
            user.id,
            f"policy-{index}.pdf",
        )

    response = api_context["client"].get(
        "/documents?limit=2&offset=1"
    )

    assert response.status_code == 200
    assert len(response.json()) == 2


def test_list_documents_rejects_invalid_pagination(api_context):
    response = api_context["client"].get("/documents?limit=101")

    assert response.status_code == 422

def test_delete_document_removes_database_records_and_pdf(api_context):
    db = api_context["db"]
    user = api_context["user"]

    document = _create_test_document(
        db, user.organization_id, user.id, "delete-me.pdf"
    )

    chunk = DocumentChunk(
        organization_id=user.organization_id,
        document_id=document.id,
        page_number=1,
        chunk_index=0,
        content="Confidential test document content.",
        metadata_json={},
    )
    db.add(chunk)
    db.commit()

    # Put a real PDF inside the isolated test storage directory.
    storage_dir = api_context["storage_dir"]
    organization_dir = storage_dir / str(user.organization_id)
    organization_dir.mkdir(parents=True, exist_ok=True)

    pdf_path = organization_dir / f"{document.id}.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\nTest document")

    document.storage_path = str(pdf_path)
    db.commit()

    response = api_context["client"].delete(
        f"/documents/{document.id}"
    )

    assert response.status_code == 200
    assert response.json()["document_id"] == str(document.id)
    assert not pdf_path.exists()

    assert db.get(Document, document.id) is None

    remaining_job = (
        db.query(DocumentJob)
        .filter(DocumentJob.document_id == document.id)
        .first()
    )
    assert remaining_job is None


def test_delete_document_returns_404_for_unknown_document(api_context):
    response = api_context["client"].delete(
        f"/documents/{uuid.uuid4()}"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Document not found."


def test_delete_document_hides_other_organization_document(api_context):
    db = api_context["db"]

    other_organization = Organization(name="Private Organization")
    db.add(other_organization)
    db.flush()

    other_user = User(
        organization_id=other_organization.id,
        email=f"{uuid.uuid4()}@example.com",
        full_name="Private User",
        password_hash="test-password-hash",
        role="member",
    )
    db.add(other_user)
    db.flush()

    document = _create_test_document(
        db,
        other_organization.id,
        other_user.id,
        "private.pdf",
    )

    response = api_context["client"].delete(
        f"/documents/{document.id}"
    )

    assert response.status_code == 404
    assert db.get(Document, document.id) is not None


def test_delete_document_does_not_remove_file_outside_storage(api_context):
    db = api_context["db"]
    user = api_context["user"]

    document = _create_test_document(
        db, user.organization_id, user.id, "unsafe-path.pdf"
    )

    outside_file = api_context["storage_dir"].parent / (
        f"protected-{uuid.uuid4()}.pdf"
    )
    outside_file.write_bytes(b"%PDF-1.4\nProtected file")

    document.storage_path = str(outside_file)
    db.commit()

    response = api_context["client"].delete(
        f"/documents/{document.id}"
    )

    assert response.status_code == 200
    assert not db.query(Document).filter(
        Document.id == document.id
    ).first()
    assert outside_file.exists()

    remaining_chunk = (
        db.query(DocumentChunk)
        .filter(DocumentChunk.document_id == document.id)
        .first()
    )
    assert remaining_chunk is None

    outside_file.unlink()

def test_delete_document_decrements_organization_storage(api_context):
    db = api_context["db"]
    user = api_context["user"]

    document = _create_test_document(
        db,
        user.organization_id,
        user.id,
        "storage-delete-test.pdf",
    )

    file_size = 125
    document.file_size_bytes = file_size

    storage = (
        db.query(OrganizationStorage)
        .filter(
            OrganizationStorage.organization_id == user.organization_id
        )
        .one()
    )
    storage.used_bytes = file_size
    db.commit()

    response = api_context["client"].delete(
        f"/documents/{document.id}"
    )

    assert response.status_code == 200

    db.refresh(storage)
    assert storage.used_bytes == 0
