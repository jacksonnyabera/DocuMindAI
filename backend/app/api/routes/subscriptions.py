from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.models.document import Document
from app.models.organization_storage import OrganizationStorage
from app.models.user import User
from app.schemas.subscription import (
    CurrentSubscriptionResponse,
    SubscriptionUsageResponse,
)
from app.services.subscription_usage import (
    SubscriptionUnavailableError,
    get_current_subscription_usage,
)

router = APIRouter(
    prefix="/subscriptions",
    tags=["Subscriptions"],
)


def _build_subscription_response(subscription, plan):
    return {
        "id": subscription.id,
        "status": subscription.status,
        "billing_interval": subscription.billing_interval,
        "currency": subscription.currency,
        "price_amount": subscription.price_amount,
        "current_period_start": subscription.current_period_start,
        "current_period_end": subscription.current_period_end,
        "cancel_at_period_end": subscription.cancel_at_period_end,
        "plan": plan,
    }


@router.get(
    "/current",
    response_model=CurrentSubscriptionResponse,
)
def get_current_subscription(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        subscription, plan, _usage = get_current_subscription_usage(
            db,
            current_user.organization_id,
        )

        response = _build_subscription_response(subscription, plan)

        db.commit()
        return response

    except SubscriptionUnavailableError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An active subscription is not available.",
        )


@router.get(
    "/usage",
    response_model=SubscriptionUsageResponse,
)
def get_subscription_usage(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        _subscription, plan, usage = get_current_subscription_usage(
            db,
            current_user.organization_id,
        )

        documents_count = db.execute(
            select(func.count(Document.id)).where(
                Document.organization_id == current_user.organization_id
            )
        ).scalar_one()

        storage = db.get(
            OrganizationStorage,
            current_user.organization_id,
        )

        if storage is None:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Organization storage usage is unavailable.",
            )

        response = {
            "period_start": usage.period_start,
            "period_end": usage.period_end,
            "ai_queries": usage.ai_queries,
            "monthly_ai_queries_limit": plan.monthly_ai_queries,
            "pages_processed": usage.pages_processed,
            "monthly_pages_processed_limit": plan.monthly_pages_processed,
            "documents_count": documents_count,
            "max_documents_limit": plan.max_documents,
            "storage_used_bytes": storage.used_bytes,
            "max_storage_bytes_limit": plan.max_storage_bytes,
        }

        db.commit()
        return response

    except SubscriptionUnavailableError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An active subscription is not available.",
        )


@router.post(
    "/cancel",
    response_model=CurrentSubscriptionResponse,
)
def cancel_subscription(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only organization owners can cancel subscriptions.",
        )

    try:
        subscription, plan, _usage = get_current_subscription_usage(
            db,
            current_user.organization_id,
        )

        subscription.cancel_at_period_end = True

        response = _build_subscription_response(subscription, plan)

        db.commit()
        return response

    except SubscriptionUnavailableError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An active subscription is not available.",
        )
