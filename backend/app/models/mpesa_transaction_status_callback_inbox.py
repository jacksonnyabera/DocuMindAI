import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    JSON,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MpesaTransactionStatusCallbackInbox(Base):
    """Durable storage for incoming Daraja Transaction Status callbacks."""

    __tablename__ = "mpesa_transaction_status_callback_inbox"

    __table_args__ = (
        UniqueConstraint(
            "payload_hash",
            name="uq_mpesa_status_callback_inbox_payload_hash",
        ),
        CheckConstraint(
            "status IN ('received', 'processed', 'rejected')",
            name="ck_mpesa_status_callback_inbox_status_valid",
        ),
        Index(
            "ix_mpesa_status_callback_inbox_status_received",
            "status",
            "received_at",
        ),
        Index(
            "ix_mpesa_status_callback_inbox_conversation",
            "originator_conversation_id",
            "conversation_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    originator_conversation_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    conversation_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    transaction_id: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    payload_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    payload: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="received",
        server_default="received",
    )

    processing_error: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )