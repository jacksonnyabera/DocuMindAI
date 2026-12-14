import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Invoice(Base):
    """Immutable billing snapshot issued for a completed payment."""

    __tablename__ = "invoices"

    __table_args__ = (
        UniqueConstraint(
            "invoice_number",
            name="uq_invoices_invoice_number",
        ),
        UniqueConstraint(
            "payment_id",
            name="uq_invoices_payment_id",
        ),
        CheckConstraint(
            "amount > 0",
            name="ck_invoices_amount_positive",
        ),
        CheckConstraint(
            "billing_interval IN ('monthly', 'annual')",
            name="ck_invoices_billing_interval_valid",
        ),
        CheckConstraint(
            "billing_period_end > billing_period_start",
            name="ck_invoices_billing_period_valid",
        ),
        Index(
            "ix_invoices_organization_issued_at",
            "organization_id",
            "issued_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )

    payment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payments.id", ondelete="RESTRICT"),
        nullable=False,
    )

    invoice_number: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
    )

    plan_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    billing_interval: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
    )

    amount: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    billing_period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    billing_period_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    payment_reference: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
