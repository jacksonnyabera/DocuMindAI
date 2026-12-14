import logging
import socket
import time
import uuid

from sqlalchemy import select

from app.core.logging_config import configure_logging
from app.db.session import get_session_factory
from app.embeddings.provider import get_embedding_provider
from app.models.document import Document
from app.services.ingestion_service import ingest_document
from app.services.job_heartbeat import JobLeaseHeartbeat
from app.services.job_queue import (
    claim_next_job,
    mark_job_completed,
    retry_or_fail_job,
)
from app.services.mpesa_transaction_status_callback_inbox_service import (
    process_received_mpesa_transaction_status_callbacks,
)
from app.services.subscription_lifecycle import expire_due_subscriptions
from app.services.worker_registry import WorkerProcessHeartbeat
from app.services.subscription_lifecycle import (
    activate_due_scheduled_subscriptions,
    expire_due_subscriptions,
)

logger = logging.getLogger("documind.worker")

POLL_INTERVAL_SECONDS = 2
ERROR_BACKOFF_SECONDS = 5
SUBSCRIPTION_MAINTENANCE_INTERVAL_SECONDS = 60
MPESA_CALLBACK_RECOVERY_INTERVAL_SECONDS = 30


def run_subscription_maintenance(session_factory) -> int:
    """Expire cancelled subscriptions and activate scheduled plans."""

    with session_factory() as db:
        try:
            expired_count = expire_due_subscriptions(db)

            activated_count = activate_due_scheduled_subscriptions(
                db
            )

            db.commit()

            if expired_count or activated_count:
                logger.info(
                    "Subscription maintenance: expired=%s activated=%s",
                    expired_count,
                    activated_count,
                )

            return expired_count + activated_count

        except Exception:
            db.rollback()
            raise


def run_mpesa_callback_recovery(session_factory) -> int:
    """Retry callbacks that were durably stored but not yet processed."""

    with session_factory() as db:
        try:
            return process_received_mpesa_transaction_status_callbacks(
                db,
                batch_size=100,
            )
        except Exception:
            db.rollback()
            raise


def process_one_job(
    worker_id: str,
    worker_heartbeat: WorkerProcessHeartbeat | None = None,
) -> bool:
    session_factory = get_session_factory()
    job = claim_next_job(session_factory, worker_id)

    if job is None:
        return False

    job_id = job["id"]
    document_id = job["document_id"]
    organization_id = job["organization_id"]

    logger.info(
        "Claimed job %s for document %s (attempt %s/%s).",
        job_id,
        document_id,
        job["attempts"],
        job["max_attempts"],
    )

    try:
        if worker_heartbeat is not None:
            worker_heartbeat.set_current_job(job_id)

        with JobLeaseHeartbeat(
            session_factory=session_factory,
            job_id=job_id,
            worker_id=worker_id,
        ):
            with session_factory() as db:
                document = db.execute(
                    select(Document).where(
                        Document.id == document_id,
                        Document.organization_id == organization_id,
                    )
                ).scalar_one_or_none()

                if document is None:
                    raise LookupError(
                        f"Document {document_id} was not found."
                    )

                if document.status != "ready":
                    embedding_provider = get_embedding_provider()

                    ingest_document(
                        db=db,
                        document_id=document_id,
                        organization_id=organization_id,
                        embedding_provider=embedding_provider,
                    )

        completed = mark_job_completed(
            session_factory=session_factory,
            job_id=job_id,
            worker_id=worker_id,
        )

        if completed:
            logger.info("Completed job %s.", job_id)
        else:
            logger.warning(
                "Job %s was processed, but this worker no longer owns its lease.",
                job_id,
            )

    except Exception as exc:
        logger.exception("Job %s failed during processing.", job_id)

        try:
            retry_or_fail_job(
                session_factory=session_factory,
                job=job,
                worker_id=worker_id,
                error=exc,
            )
        except Exception:
            logger.exception(
                "Could not record retry or failure state for job %s. "
                "Lease recovery will handle it if necessary.",
                job_id,
            )

    finally:
        if worker_heartbeat is not None:
            try:
                worker_heartbeat.set_current_job(None)
            except Exception:
                logger.exception(
                    "Could not clear current job for worker %s.",
                    worker_id,
                )

    return True


def main() -> None:
    worker_id = f"{socket.gethostname()}-{uuid.uuid4().hex[:12]}"

    configure_logging()
    session_factory = get_session_factory()

    last_subscription_maintenance = (
        time.monotonic() - SUBSCRIPTION_MAINTENANCE_INTERVAL_SECONDS
    )

    last_mpesa_callback_recovery = (
        time.monotonic() - MPESA_CALLBACK_RECOVERY_INTERVAL_SECONDS
    )

    with WorkerProcessHeartbeat(
        session_factory=session_factory,
        worker_id=worker_id,
    ) as worker_heartbeat:
        logger.info("DocuMind worker started: %s", worker_id)

        try:
            while True:
                try:
                    now = time.monotonic()

                    if (
                        now - last_subscription_maintenance
                        >= SUBSCRIPTION_MAINTENANCE_INTERVAL_SECONDS
                    ):
                        last_subscription_maintenance = now

                        try:
                            run_subscription_maintenance(session_factory)
                        except Exception:
                            logger.exception(
                                "Subscription lifecycle maintenance failed."
                            )

                    if (
                        now - last_mpesa_callback_recovery
                        >= MPESA_CALLBACK_RECOVERY_INTERVAL_SECONDS
                    ):
                        last_mpesa_callback_recovery = now

                        try:
                            recovered_count = run_mpesa_callback_recovery(
                                session_factory
                            )

                            if recovered_count:
                                logger.info(
                                    "Recovered %s M-Pesa callback(s).",
                                    recovered_count,
                                )

                        except Exception:
                            logger.exception(
                                "M-Pesa callback recovery failed."
                            )

                    claimed = process_one_job(
                        worker_id,
                        worker_heartbeat,
                    )

                    if not claimed:
                        time.sleep(POLL_INTERVAL_SECONDS)

                except KeyboardInterrupt:
                    raise
                except Exception:
                    logger.exception(
                        "Worker loop encountered an unexpected error."
                    )
                    time.sleep(ERROR_BACKOFF_SECONDS)

        except KeyboardInterrupt:
            logger.info("Worker shutdown requested.")

    logger.info("DocuMind worker stopped: %s", worker_id)


if __name__ == "__main__":
    main()
