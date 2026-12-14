import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.mpesa_transaction_status_callback_inbox import (
    MpesaTransactionStatusCallbackInbox,
)
from app.schemas.mpesa_callback import MpesaTransactionStatusResult
from datetime import datetime, timezone

from app.services.mpesa_transaction_status_callback_service import (
    MpesaTransactionStatusCallbackConflictError,
    MpesaTransactionStatusCallbackMismatchError,
    MpesaTransactionStatusCheckNotFoundError,
    process_mpesa_transaction_status_callback,
)
from app.services.mpesa_payment_reconciliation import (
    reconcile_verified_mpesa_payment,
)
from app.models.mpesa_transaction_status_check import (
    MpesaTransactionStatusCheck,
)

def persist_mpesa_transaction_status_callback(
    db: Session,
    callback: MpesaTransactionStatusResult,
) -> MpesaTransactionStatusCallbackInbox:
    """Durably store a Daraja callback before business processing.

    Identical payloads are idempotent. This function does not process
    callbacks or modify payment state.
    """

    payload: dict[str, Any] = callback.model_dump(
        mode="json",
        by_alias=True,
        exclude_none=False,
    )

    canonical_payload = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    payload_hash = hashlib.sha256(
        canonical_payload.encode("utf-8")
    ).hexdigest()

    inbox_record = MpesaTransactionStatusCallbackInbox(
        originator_conversation_id=callback.originator_conversation_id,
        conversation_id=callback.conversation_id,
        transaction_id=callback.transaction_id,
        payload_hash=payload_hash,
        payload=payload,
        status="received",
    )

    try:
        with db.begin_nested():
            db.add(inbox_record)
            db.flush()

    
    except IntegrityError:
        # The savepoint has rolled back. The outer transaction remains
        # usable, allowing us to look up a concurrently inserted duplicate.
        try:
            existing = db.scalar(
                select(MpesaTransactionStatusCallbackInbox).where(
                    MpesaTransactionStatusCallbackInbox.payload_hash
                    == payload_hash
                )
            )
        except Exception:
            db.rollback()
            raise

        if existing is None:
            db.rollback()
            raise

        db.commit()
        return existing


    except Exception:
        db.rollback()
        raise

    try:
        db.commit()
        db.refresh(inbox_record)
        return inbox_record

    except Exception:
        db.rollback()
        raise

def process_received_mpesa_transaction_status_callbacks(
    db: Session,
    *,
    batch_size: int = 100,
) -> int:
    """Retry stored callbacks whose transaction-status requests may now exist.

    Unmatched callbacks remain in received state for a future retry.
    Successfully processed callbacks are marked processed.
    Permanently mismatched callbacks are marked rejected.
    """

    records = db.scalars(
        select(MpesaTransactionStatusCallbackInbox)
        .where(
            MpesaTransactionStatusCallbackInbox.status == "received"
        )
        .order_by(
            MpesaTransactionStatusCallbackInbox.received_at.asc()
        )
        .limit(batch_size)
    ).all()

    processed_count = 0

    for record in records:
        record_id = record.id

        try:
            callback = MpesaTransactionStatusResult.model_validate(
                record.payload
            )

            process_mpesa_transaction_status_callback(
                db,
                callback,
            )

            status_check = db.scalar(
                select(MpesaTransactionStatusCheck).where(
                    MpesaTransactionStatusCheck.originator_conversation_id
                    == callback.originator_conversation_id,
                    MpesaTransactionStatusCheck.conversation_id
                    == callback.conversation_id,
                )
            )

            if status_check is not None and status_check.status == "succeeded":
                reconcile_verified_mpesa_payment(
                    db,
                    status_check.payment_id,
                )

            # The callback service commits its own transaction.
            db.refresh(record)
            record.status = "processed"
            record.processed_at = datetime.now(timezone.utc)
            record.processing_error = None
            db.commit()

            processed_count += 1

        except MpesaTransactionStatusCheckNotFoundError:
            # The request IDs are still unavailable. Keep this callback
            # received so a later recovery cycle can retry it.
            db.rollback()

        except (
            MpesaTransactionStatusCallbackMismatchError,
            MpesaTransactionStatusCallbackConflictError,
        ) as exc:
            db.rollback()

            inbox_record = db.get(
                MpesaTransactionStatusCallbackInbox,
                record_id,
            )

            if inbox_record is not None:
                inbox_record.status = "rejected"
                inbox_record.processing_error = str(exc)[:500]
                inbox_record.processed_at = datetime.now(timezone.utc)
                db.commit()

        except Exception:
            db.rollback()
            raise

    return processed_count