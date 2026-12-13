import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MpesaTransactionStatusCheck(Base):
    """Auditable record of an independent Daraja transaction-status request."""

    __tablename__ = "mpesa_transaction_status_checks"

    __table_args__ = (
        UniqueConstraint(
            "originator_conversation_id",
            name="uq_mpesa_status_originator_conversation",
        ),
        UniqueConstraint(
            "conversation_id",
            name="uq_mpesa_status_conversation",
        ),
        CheckConstraint(
            "status IN ('requesting', 'pending', 'succeeded', "
            "'failed', 'rejected', 'timed_out')",
            name="ck_mpesa_status_check_status_valid",
        ),
        Index(
            "uq_mpesa_status_check_active_payment",
            "payment_id",
            unique=True,
            postgresql_where=text("status IN ('requesting', 'pending')"),
        ),
        Index(
            "ix_mpesa_status_check_payment_created",
            "payment_id",
            "created_at",
        ),
        Index(
            "ix_mpesa_status_check_status_created",
            "status",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    payment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payments.id", ondelete="RESTRICT"),
        nullable=False,
    )

    transaction_id: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    originator_conversation_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    conversation_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="requesting",
        server_default=text("'requesting'"),
    )

    result_code: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    result_description: Mapped[str | None] = mapped_column(
        String(1024),
        nullable=True,
    )

    returned_receipt_number: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    returned_amount_kes: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    transaction_status: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    callback_received_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
