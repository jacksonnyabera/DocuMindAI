from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, field_validator
from app.services.mpesa_stk import (
    MpesaSTKClient,
    MpesaSTKValidationError,
)

class PaymentInitiationRequest(BaseModel):
    plan_id: UUID
    billing_interval: Literal["monthly", "annual"]
    phone_number: str

    @field_validator("phone_number")
    @classmethod
    def validate_phone_number(cls, value: str) -> str:
        try:
            return MpesaSTKClient.normalize_phone_number(value)
        except MpesaSTKValidationError as exc:
            raise ValueError(str(exc)) from exc

class PaymentInitiationResponse(BaseModel):
    id: UUID
    plan_id: UUID
    status: str
    provider: str
    billing_interval: str
    currency: str
    amount: int
    created_at: datetime
    checkout_request_id: str | None = None
    merchant_request_id: str | None = None
