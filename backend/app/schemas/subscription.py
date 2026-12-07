
from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class SubscriptionPlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    currency: str
    monthly_price_amount: int
    annual_price_amount: int | None
    max_documents: int | None
    max_storage_bytes: int | None
    monthly_ai_queries: int | None
    monthly_pages_processed: int | None


class CurrentSubscriptionResponse(BaseModel):
    id: UUID
    status: str
    billing_interval: str
    currency: str
    price_amount: int
    current_period_start: datetime
    current_period_end: datetime
    cancel_at_period_end: bool
    plan: SubscriptionPlanResponse


class SubscriptionUsageResponse(BaseModel):
    period_start: date
    period_end: date

    ai_queries: int
    monthly_ai_queries_limit: int | None

    pages_processed: int
    monthly_pages_processed_limit: int | None

    documents_count: int
    max_documents_limit: int | None

    storage_used_bytes: int
    max_storage_bytes_limit: int | None
