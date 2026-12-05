import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class OrganizationUsage(Base):
    """Monthly usage counters shared by an organization."""

    __tablename__ = "organization_usage"

    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "period_start",
            name="uq_organization_usage_org_period",
        ),
        CheckConstraint(
            "ai_queries >= 0",
            name="ck_organization_usage_queries_nonnegative",
        ),
        CheckConstraint(
            "pages_processed >= 0",
            name="ck_organization_usage_pages_nonnegative",
        ),
        CheckConstraint(
            "documents_uploaded >= 0",
            name="ck_organization_usage_documents_nonnegative",
        ),
        CheckConstraint(
            "storage_bytes_uploaded >= 0",
            name="ck_organization_usage_storage_nonnegative",
        ),
        CheckConstraint(
            "period_end > period_start",
            name="ck_organization_usage_period_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    period_start: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    period_end: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    ai_queries: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    pages_processed: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    documents_uploaded: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    storage_bytes_uploaded: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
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