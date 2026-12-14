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


class PaymentHistoryItem(BaseModel):
    id: UUID
    plan_id: UUID
    status: str
    provider: str
    billing_interval: str
    currency: str
    amount: int
    provider_reference: str | None = None
    created_at: datetime


class PaymentHistoryResponse(BaseModel):
    items: list[PaymentHistoryItem]
    total: int
    limit: int
    offset: int


class PaymentDetailResponse(PaymentHistoryItem):
    subscription_id: UUID | None = None
    failure_reason: str | None = None
    updated_at: datetime


class InvoiceResponse(BaseModel):
    id: UUID
    payment_id: UUID
    invoice_number: str
    plan_name: str
    billing_interval: str
    currency: str
    amount: int
    billing_period_start: datetime
    billing_period_end: datetime
    payment_reference: str
    issued_at: datetime

