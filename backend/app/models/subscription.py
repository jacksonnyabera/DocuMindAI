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


class Subscription(Base):
    """A subscription belonging to an organization."""

    __tablename__ = "subscriptions"

    __table_args__ = (
        UniqueConstraint(
            "organization_id",
             "id",
            name="uq_subscriptions_organization_id_id",
        ),
        Index(
            "uq_subscriptions_one_current_per_org",
            "organization_id",
            unique=True,
            postgresql_where=text(
                "status IN ('trialing', 'active', 'past_due') "
                "AND ended_at IS NULL"
            ),
        ),
        Index(
            "uq_subscriptions_one_scheduled_per_org",
            "organization_id",
            unique=True,
            postgresql_where=text(
                "status = 'scheduled' AND ended_at IS NULL"
            ),
        ),
       CheckConstraint(
           "price_amount >= 0",
           name="ck_subscriptions_price_nonnegative",
        ),
        CheckConstraint(
           "billing_interval IN ('monthly', 'annual')",
            name="ck_subscriptions_billing_interval_valid",
        ),
        CheckConstraint(
            "status IN ('trialing', 'active', 'past_due', 'scheduled','cancelled', 'expired')",
            name="ck_subscriptions_status_valid",
        ),
        CheckConstraint(
            "current_period_end > current_period_start",
            name="ck_subscriptions_period_valid",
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

    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("subscription_plans.id", ondelete="RESTRICT"),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )

    billing_interval: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="monthly",
        server_default=text("'monthly'"),
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="KES",
        server_default=text("'KES'"),
    )

    price_amount: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    current_period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    current_period_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    cancel_at_period_end: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
        server_default=text("false"),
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