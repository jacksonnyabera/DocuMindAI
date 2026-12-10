
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Payment(Base):
    """A payment transaction for an organization's subscription purchase."""

    __tablename__ = "payments"

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "subscription_id"],
            ["subscriptions.organization_id", "subscriptions.id"],
            name="fk_payments_organization_subscription",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "organization_id",
            "idempotency_key",
            name="uq_payments_organization_idempotency_key",
        ),
        CheckConstraint(
            "amount > 0",
            name="ck_payments_amount_positive",
        ),
        CheckConstraint(
            "billing_interval IN ('monthly', 'annual')",
            name="ck_payments_billing_interval_valid",
        ),
        CheckConstraint(
            "status IN ('pending', 'completed', 'failed', 'cancelled')",
            name="ck_payments_status_valid",
        ),
        Index(
            "uq_payments_provider_checkout_request",
            "provider",
            "checkout_request_id",
            unique=True,
            postgresql_where=text("checkout_request_id IS NOT NULL"),
        ),
        Index(
            "uq_payments_provider_merchant_request",
            "provider",
            "merchant_request_id",
            unique=True,
            postgresql_where=text("merchant_request_id IS NOT NULL"),
        ),
        Index(
            "uq_payments_provider_reference",
            "provider",
            "provider_reference",
            unique=True,
            postgresql_where=text("provider_reference IS NOT NULL"),
        ),
        Index("ix_payments_organization_created", "organization_id", "created_at"),
        Index("ix_payments_status_created", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )

    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("subscription_plans.id", ondelete="RESTRICT"),
        nullable=False,
    )

    subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        nullable=True,
    )

    provider: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="mpesa",
        server_default=text("'mpesa'"),
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )

    billing_interval: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="KES",
        server_default=text("'KES'"),
    )

    amount: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    idempotency_key: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    checkout_request_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    merchant_request_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    provider_reference: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    failure_reason: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    # M-Pesa callback result details
    provider_result_code: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    provider_result_description: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    provider_receipt_number: Mapped[str | None] = mapped_column(
        String(30),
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
