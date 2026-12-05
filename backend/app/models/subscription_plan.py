import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SubscriptionPlan(Base):
    """A configurable subscription plan offered by DocuMind AI."""

    __tablename__ = "subscription_plans"

    __table_args__ = (
        CheckConstraint(
            "monthly_price_amount >= 0",
            name="ck_subscription_plans_monthly_price_nonnegative",
        ),
        CheckConstraint(
            "annual_price_amount IS NULL OR annual_price_amount >= 0",
            name="ck_subscription_plans_annual_price_nonnegative",
        ),
        CheckConstraint(
            "max_documents IS NULL OR max_documents >= 0",
            name="ck_subscription_plans_documents_nonnegative",
        ),
        CheckConstraint(
            "max_storage_bytes IS NULL OR max_storage_bytes >= 0",
            name="ck_subscription_plans_storage_nonnegative",
        ),
        CheckConstraint(
            "monthly_ai_queries IS NULL OR monthly_ai_queries >= 0",
            name="ck_subscription_plans_queries_nonnegative",
        ),
        CheckConstraint(
            "monthly_pages_processed IS NULL "
            "OR monthly_pages_processed >= 0",
            name="ck_subscription_plans_pages_nonnegative",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    slug: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        unique=True,
        index=True,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="KES",
        server_default=text("'KES'"),
    )

    monthly_price_amount: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    annual_price_amount: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    max_documents: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    max_storage_bytes: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    monthly_ai_queries: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    monthly_pages_processed: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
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