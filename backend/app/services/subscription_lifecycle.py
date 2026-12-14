from datetime import datetime, timezone

from sqlalchemy import update, select
from sqlalchemy.orm import Session

from app.models.subscription import Subscription

from app.models.organization import Organization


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

def activate_due_scheduled_subscriptions(
    db: Session,
    now: datetime | None = None,
) -> int:
    """Activate scheduled subscriptions whose start time has arrived.

    Expired current subscriptions are ended before activation so the
    one-current-subscription database constraint remains satisfied.

    The caller owns the transaction.
    """

    if now is None:
        now = datetime.now(timezone.utc)
    else:
        now = _as_utc(now)

    organization_ids = db.scalars(
        select(Subscription.organization_id)
        .where(
            Subscription.status == "scheduled",
            Subscription.ended_at.is_(None),
            Subscription.current_period_start <= now,
        )
        .distinct()
    ).all()

    activated_count = 0

    for organization_id in organization_ids:
        organization = db.scalar(
            select(Organization)
            .where(Organization.id == organization_id)
            .with_for_update()
        )

        if organization is None:
            continue

        scheduled_subscriptions = db.scalars(
            select(Subscription)
            .where(
                Subscription.organization_id == organization_id,
                Subscription.status == "scheduled",
                Subscription.ended_at.is_(None),
                Subscription.current_period_start <= now,
            )
            .order_by(Subscription.current_period_start.asc())
            .with_for_update()
        ).all()

        for scheduled in scheduled_subscriptions:
            current_subscriptions = db.scalars(
                select(Subscription)
                .where(
                    Subscription.organization_id == organization_id,
                    Subscription.status.in_(
                        ["active", "trialing", "past_due"]
                    ),
                    Subscription.ended_at.is_(None),
                )
                .with_for_update()
            ).all()

            # Do not activate while another subscription still has
            # unused time remaining.
            if any(
                _as_utc(current.current_period_end) > now
                for current in current_subscriptions
            ):
                continue

            for current in current_subscriptions:
                current_end = _as_utc(
                    current.current_period_end
                )
                current.status = "expired"
                current.ended_at = current_end

            # Release the partial unique current-subscription index
            # before making the scheduled subscription active.
            db.flush()

            scheduled.status = "active"
            activated_count += 1

            db.flush()

    return activated_count


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)
