from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class PaymentInitiationRequest(BaseModel):
    plan_id: UUID
    billing_interval: Literal["monthly", "annual"]


class PaymentInitiationResponse(BaseModel):
    id: UUID
    plan_id: UUID
    status: str
    provider: str
    billing_interval: str
    currency: str
    amount: int
    created_at: datetime
