import math
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.document_processing.pipeline import process_pdf
from app.embeddings.base import EmbeddingProvider
from app.models.document import Document
from app.models.document_chunk import DocumentChunk
from app.models.organization import Organization
from app.services.subscription_usage import (
    check_page_processing_quota,
    get_current_subscription_usage,
)


def ingest_document(
    db: Session,
    document_id: uuid.UUID,
    organization_id: uuid.UUID,
    embedding_provider: EmbeddingProvider,
) -> dict:
    """Process a PDF and persist its embedded chunks exactly once when ready."""

    try:
        # Check ownership without acquiring a row lock.
        # This preserves the expected 404 behavior for documents belonging
        # to another organization, even if that organization has no subscription.
        document = db.execute(
            select(Document).where(
                Document.id == document_id,
                Document.organization_id == organization_id,
            )
        ).scalar_one_or_none()

        if document is None:
            raise LookupError(
                "Document not found in this organization."
            )

        # A previous worker may have committed the document before
        # crashing while updating the corresponding queue job.
        if document.status == "ready":
            result = {
                "document_id": str(document.id),
                "filename": document.filename,
                "total_pages": document.total_pages,
                "total_chunks": document.total_chunks,
                "status": "ready",
            }
            db.rollback()
            return result

        # Lock ordering:
        # Organization -> Subscription -> Usage -> Document.
        # This is consistent with other organization-level mutations.
        _, plan, usage = get_current_subscription_usage(
            db,
            organization_id,
        )

        # Re-fetch and lock the document after acquiring organization
        # and usage locks. Another worker may have processed it meanwhile.
        document = db.execute(
            select(Document)
            .where(
                Document.id == document_id,
                Document.organization_id == organization_id,
            )
            .with_for_update()
        ).scalar_one_or_none()

        if document is None:
            raise LookupError(
                "Document not found in this organization."
            )

        if document.status == "ready":
            result = {
                "document_id": str(document.id),
                "filename": document.filename,
                "total_pages": document.total_pages,
                "total_chunks": document.total_chunks,
                "status": "ready",
            }
            db.rollback()
            return result

        document.status = "processing"
        db.flush()

        # Extract PDF content before generating embeddings.
        processed = process_pdf(document.storage_path)
        total_pages = processed["total_pages"]

        # Enforce the page quota before generating embeddings.
        check_page_processing_quota(
            plan,
            usage,
            total_pages,
        )

        chunks = processed["chunks"]

        if not chunks:
            raise ValueError(
                "The PDF contains no extractable text."
            )

        texts = [chunk["text"] for chunk in chunks]
        embeddings = embedding_provider.embed_documents(texts)

        if len(embeddings) != len(chunks):
            raise ValueError(
                "The embedding provider returned an incorrect "
                "number of embeddings."
            )

        validated_embeddings = []

        for embedding in embeddings:
            if not isinstance(embedding, (list, tuple)):
                raise ValueError(
                    "Each embedding must be a list."
                )

            if len(embedding) != embedding_provider.dimensions:
                raise ValueError(
                    "Embedding dimensions do not match the provider."
                )

            vector = []

            for value in embedding:
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                ):
                    raise ValueError(
                        "Embeddings must contain finite numeric values."
                    )

                vector.append(float(value))

            validated_embeddings.append(vector)

        # Replace any previous chunks for this document.
        db.query(DocumentChunk).filter(
            DocumentChunk.document_id == document.id,
            DocumentChunk.organization_id == organization_id,
        ).delete(synchronize_session=False)

        stored_chunks = [
            DocumentChunk(
                organization_id=organization_id,
                document_id=document.id,
                page_number=chunk["page_number"],
                chunk_index=chunk["chunk_index"],
                content=chunk["text"],
                embedding_vector=embedding,
                metadata_json={
                    "filename": chunk["filename"],
                    "chunk_index": chunk["chunk_index"],
                },
            )
            for chunk, embedding in zip(
                chunks,
                validated_embeddings,
            )
        ]

        db.add_all(stored_chunks)

        document.total_pages = total_pages
        document.total_chunks = len(stored_chunks)
        document.status = "ready"

        # Charge pages only when ingestion succeeds.
        # Usage and document changes commit atomically.
        usage.pages_processed += total_pages

        db.commit()

        return {
            "document_id": str(document.id),
            "filename": document.filename,
            "total_pages": document.total_pages,
            "total_chunks": document.total_chunks,
            "status": document.status,
        }

    except Exception:
        db.rollback()

        # Record failure in a fresh transaction.
        # Lock the organization first to preserve lock ordering.
        try:
            db.execute(
                select(Organization)
                .where(Organization.id == organization_id)
                .with_for_update()
            ).scalar_one_or_none()

            failed_document = db.execute(
                select(Document)
                .where(
                    Document.id == document_id,
                    Document.organization_id == organization_id,
                )
                .with_for_update()
            ).scalar_one_or_none()

            if (
                failed_document is not None
                and failed_document.status != "ready"
            ):
                failed_document.status = "failed"
                db.commit()

        except Exception:
            db.rollback()

        raise
