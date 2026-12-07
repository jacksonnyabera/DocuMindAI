from datetime import datetime, timezone

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models.subscription import Subscription


ACTIVE_SUBSCRIPTION_STATUSES = (
    "trialing",
    "active",
    "past_due",
)


def expire_due_subscriptions(
    db: Session,
    now: datetime | None = None,
) -> int:
    """
    Expire subscriptions whose scheduled cancellation period has ended.

    The operation is atomic and idempotent. It preserves subscription
    records and only changes subscriptions that are still eligible
    for expiration.

    The caller is responsible for committing or rolling back.
    """

    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)

    statement = (
        update(Subscription)
        .where(
            Subscription.cancel_at_period_end.is_(True),
            Subscription.status.in_(ACTIVE_SUBSCRIPTION_STATUSES),
            Subscription.ended_at.is_(None),
            Subscription.current_period_end <= now,
        )
        .values(
            status="expired",
            ended_at=now,
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )

    result = db.execute(statement)

    return result.rowcount or 0
