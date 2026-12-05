
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.organization import Organization
from app.models.organization_usage import OrganizationUsage
from app.models.subscription import Subscription
from app.models.subscription_plan import SubscriptionPlan


class SubscriptionUnavailableError(Exception):
    """Raised when an organization has no valid active subscription."""


class AIQueryQuotaExceededError(Exception):
    """Raised when an organization has exhausted its AI-query quota."""

class PageQuotaExceededError(Exception):
    """Raised when processing a PDF would exceed the page quota."""


def _to_utc_date(value):
    """Convert a subscription datetime into a UTC calendar date."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc).date()


def get_current_subscription_usage(
    db: Session,
    organization_id: uuid.UUID,
):
    """
    Lock the organization and retrieve its active subscription,
    plan, and usage record for the current billing period.

    The organization lock serializes usage changes across employees.
    The caller owns the transaction and must commit or roll it back.
    """

    organization = db.execute(
        select(Organization)
        .where(Organization.id == organization_id)
        .with_for_update()
    ).scalar_one_or_none()

    if organization is None:
        raise SubscriptionUnavailableError(
            "Organization was not found."
        )

    subscription_result = (
        db.query(Subscription, SubscriptionPlan)
        .join(
            SubscriptionPlan,
            Subscription.plan_id == SubscriptionPlan.id,
        )
        .filter(
            Subscription.organization_id == organization_id,
            Subscription.status.in_(
                ["active", "trialing", "past_due"]
            ),
            Subscription.current_period_end
            > datetime.now(timezone.utc),
            Subscription.ended_at.is_(None),
            SubscriptionPlan.is_active.is_(True),
        )
        .order_by(Subscription.created_at.desc())
        .with_for_update(of=Subscription)
        .first()
    )

    if subscription_result is None:
        raise SubscriptionUnavailableError(
            "Organization does not have an active subscription."
        )

    subscription, plan = subscription_result

    period_start = _to_utc_date(
        subscription.current_period_start
    )
    period_end = _to_utc_date(
        subscription.current_period_end
    )

    if period_end <= period_start:
        raise SubscriptionUnavailableError(
            "Subscription billing period is invalid."
        )

    usage = db.execute(
        select(OrganizationUsage)
        .where(
            OrganizationUsage.organization_id == organization_id,
            OrganizationUsage.period_start == period_start,
        )
        .with_for_update()
    ).scalar_one_or_none()

    if usage is None:
        usage = OrganizationUsage(
            organization_id=organization_id,
            period_start=period_start,
            period_end=period_end,
        )
        db.add(usage)
        db.flush()
    elif usage.period_end != period_end:
        usage.period_end = period_end

    return subscription, plan, usage


def check_ai_query_quota(
    plan: SubscriptionPlan,
    usage: OrganizationUsage,
):
    """Raise an exception if the organization has reached its AI quota."""

    limit = plan.monthly_ai_queries

    if limit is not None and usage.ai_queries >= limit:
        raise AIQueryQuotaExceededError(
            "Your organization has reached its monthly AI query limit."
        )
    
def check_page_processing_quota(
    plan: SubscriptionPlan,
    usage: OrganizationUsage,
    pages_to_process: int,
):
    """Raise an exception if processing would exceed the page quota."""

    if pages_to_process <= 0:
        raise ValueError("The PDF must contain at least one page.")

    limit = plan.monthly_pages_processed

    if (
        limit is not None
        and usage.pages_processed + pages_to_process > limit
    ):
        raise PageQuotaExceededError(
            "Your organization has insufficient remaining pages "
            "in its current billing period."
        )
