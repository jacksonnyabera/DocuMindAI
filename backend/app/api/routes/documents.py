import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.embeddings.provider import get_embedding_provider
from app.models.document import Document
from app.models.document_job import DocumentJob
from app.models.organization import Organization
from app.models.organization_storage import OrganizationStorage
from app.models.subscription import Subscription
from app.models.subscription_plan import SubscriptionPlan
from app.models.user import User
from app.schemas.document import DocumentResponse
from app.services.ingestion_service import ingest_document
from app.services.subscription_usage import (
    PageQuotaExceededError,
    SubscriptionUnavailableError,
)


router = APIRouter(prefix="/documents", tags=["Documents"])
logger = logging.getLogger("documind.documents")
logger.setLevel(logging.INFO)

CHUNK_SIZE = 1024 * 1024  # 1 MB


def safe_filename(filename: str | None) -> str:
    """Convert an uploaded filename into a safe display name."""

    name = (filename or "document.pdf").replace("\\", "/")
    name = name.split("/")[-1].strip()

    if not name or name in {".", ".."}:
        name = "document.pdf"

    if not name.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF files are accepted.",
        )

    return name[:255]


def get_organization_quota(
    db: Session,
    organization_id: uuid.UUID,
):
    """Get the organization's current subscription and plan limits."""

    now = datetime.now(timezone.utc)

    subscription = (
        db.query(Subscription, SubscriptionPlan)
        .join(
            SubscriptionPlan,
            Subscription.plan_id == SubscriptionPlan.id,
        )
        .filter(
            Subscription.organization_id == organization_id,
            Subscription.status.in_(
                ["active", "trialing", "past_due"]
            ),
            Subscription.current_period_end > now,
            Subscription.ended_at.is_(None),
            SubscriptionPlan.is_active.is_(True),
        )
        .order_by(Subscription.created_at.desc())
        .first()
    )

    if subscription is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your organization does not have an active subscription.",
        )

    return subscription


def _document_response(
    document: Document,
    job: DocumentJob | None,
):
    """Build a response without exposing internal storage or worker errors."""

    return {
        "id": document.id,
        "filename": document.filename,
        "file_type": document.file_type,
        "status": document.status,
        "total_pages": document.total_pages,
        "total_chunks": document.total_chunks,
        "created_at": document.created_at,
        "updated_at": document.updated_at,
        "job_status": job.status if job else None,
        "job_attempts": job.attempts if job else None,
        "job_max_attempts": job.max_attempts if job else None,
        "processing_duration_ms": (
            job.processing_duration_ms if job else None
        ),
        "job_finished_at": job.finished_at if job else None,
    }


@router.get("", response_model=list[DocumentResponse])
def list_documents(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List documents belonging only to the authenticated user's organization."""

    rows = (
        db.query(Document, DocumentJob)
        .outerjoin(
            DocumentJob,
            (DocumentJob.document_id == Document.id)
            & (DocumentJob.organization_id == Document.organization_id),
        )
        .filter(Document.organization_id == current_user.organization_id)
        .order_by(Document.created_at.desc(), Document.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    return [
        _document_response(document, job)
        for document, job in rows
    ]


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retrieve one document, scoped to the authenticated organization."""

    row = (
        db.query(Document, DocumentJob)
        .outerjoin(
            DocumentJob,
            (DocumentJob.document_id == Document.id)
            & (DocumentJob.organization_id == Document.organization_id),
        )
        .filter(
            Document.id == document_id,
            Document.organization_id == current_user.organization_id,
        )
        .first()
    )

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    document, job = row
    return _document_response(document, job)


@router.delete("/{document_id}")
def delete_document(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete an organization's document and update storage accounting."""

    organization_id = current_user.organization_id

    try:
        # Lock the organization first to serialize document mutations.
        organization = (
            db.query(Organization)
            .filter(Organization.id == organization_id)
            .with_for_update()
            .first()
        )

        if organization is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Organization not found.",
            )

        storage = (
            db.query(OrganizationStorage)
            .filter(
                OrganizationStorage.organization_id == organization_id
            )
            .with_for_update()
            .first()
        )

        if storage is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Organization storage accounting is unavailable.",
            )

        document = (
            db.query(Document)
            .filter(
                Document.id == document_id,
                Document.organization_id == organization_id,
            )
            .with_for_update()
            .first()
        )

        if document is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found.",
            )

        stored_path = document.storage_path

        storage.used_bytes = max(
            0,
            storage.used_bytes - document.file_size_bytes,
        )

        db.delete(document)
        db.commit()

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()

        logger.exception(
            "Database deletion failed for document %s.",
            document_id,
        )

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not delete the document.",
        )

    # Database deletion is committed. Clean up the physical PDF.
    storage_root = Path(settings.storage_dir).resolve()
    file_path = Path(stored_path)

    if not file_path.is_absolute():
        file_path = storage_root / file_path

    file_path = file_path.resolve()

    try:
        file_path.relative_to(storage_root)

    except ValueError:
        logger.error(
            "Refusing to delete document file outside storage directory: %s",
            file_path,
        )

    else:
        try:
            file_path.unlink(missing_ok=True)

        except OSError:
            logger.exception(
                "Document %s was deleted from the database, "
                "but its file could not be removed: %s",
                document_id,
                file_path,
            )

    return {
        "message": "Document deleted successfully.",
        "document_id": str(document_id),
    }


@router.post(
    "/upload",
    status_code=status.HTTP_201_CREATED,
)
def upload_document(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Save a PDF, enforce subscription quotas, and enqueue processing."""

    if file.content_type != "application/pdf":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="The uploaded file must have PDF content type.",
        )

    filename = safe_filename(file.filename)

    organization_id = current_user.organization_id
    document_id = uuid.uuid4()

    organization_dir = (
        Path(settings.storage_dir) / str(organization_id)
    )

    storage_path = organization_dir / f"{document_id}.pdf"

    total_bytes = 0
    first_chunk = True

    try:
        # Serialize document mutations for this organization.
        organization = (
            db.query(Organization)
            .filter(Organization.id == organization_id)
            .with_for_update()
            .first()
        )

        if organization is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Organization not found.",
            )

        # Returns (Subscription, SubscriptionPlan).
        subscription, plan = get_organization_quota(
            db,
            organization_id,
        )

        storage = (
            db.query(OrganizationStorage)
            .filter(
                OrganizationStorage.organization_id == organization_id
            )
            .with_for_update()
            .first()
        )

        if storage is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Organization storage accounting is unavailable.",
            )

        # Enforce the maximum number of currently stored documents.
        document_count = (
            db.query(func.count(Document.id))
            .filter(Document.organization_id == organization_id)
            .scalar()
            or 0
        )

        if (
            plan.max_documents is not None
            and document_count >= plan.max_documents
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your plan's document limit has been reached.",
            )

        organization_dir.mkdir(parents=True, exist_ok=True)

        with storage_path.open("xb") as destination:
            while True:
                content = file.file.read(CHUNK_SIZE)

                if not content:
                    break

                total_bytes += len(content)

                if total_bytes > settings.max_upload_size:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail="PDF exceeds the maximum upload size.",
                    )

                # Enforce the organization's storage quota while streaming.
                if (
                    plan.max_storage_bytes is not None
                    and storage.used_bytes + total_bytes
                    > plan.max_storage_bytes
                ):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Your plan's storage limit has been reached.",
                    )

                if first_chunk:
                    if not content.startswith(b"%PDF-"):
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Invalid PDF file signature.",
                        )

                    first_chunk = False

                destination.write(content)

        if total_bytes == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file is empty.",
            )

        document = Document(
            id=document_id,
            organization_id=organization_id,
            uploaded_by=current_user.id,
            filename=filename,
            file_type="application/pdf",
            storage_path=str(storage_path),
            file_size_bytes=total_bytes,
            status="pending",
            total_pages=0,
            total_chunks=0,
        )

        job = DocumentJob(
            organization_id=organization_id,
            document_id=document_id,
            status="pending",
            attempts=0,
            max_attempts=3,
        )

        # Update permanent storage accounting in the same transaction.
        storage.used_bytes += total_bytes

        db.add(document)
        db.add(job)
        db.commit()
        db.refresh(document)

        return {
            "id": str(document.id),
            "filename": document.filename,
            "status": document.status,
            "job_status": job.status,
            "message": "PDF uploaded and queued for processing.",
        }

    except HTTPException:
        db.rollback()
        storage_path.unlink(missing_ok=True)
        raise

    except Exception:
        db.rollback()
        storage_path.unlink(missing_ok=True)

        logger.exception(
            "Failed to upload document for organization %s.",
            organization_id,
        )

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save the uploaded document.",
        )

    finally:
        file.file.close()


@router.post("/{document_id}/process")
def process_uploaded_document(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Manually process a document belonging to the current organization."""

    try:
        return ingest_document(
            db=db,
            document_id=document_id,
            organization_id=current_user.organization_id,
            embedding_provider=get_embedding_provider(),
        )

    except PageQuotaExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        )

    except SubscriptionUnavailableError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An active subscription is required to process documents.",
        )

    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        )
