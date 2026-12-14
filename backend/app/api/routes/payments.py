from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status, Query
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.models.payment import Payment
from app.models.user import User
from app.schemas.payment import (
    PaymentInitiationRequest,
    PaymentInitiationResponse,
)
from app.schemas.mpesa_callback import (
    MpesaCallbackRequest,
    MpesaTransactionStatusCallbackRequest,
)
from app.services.mpesa_oauth import (
    MpesaOAuthClient,
    MpesaOAuthConfigurationError,
    MpesaOAuthError,
)
from app.services.mpesa_payment_service import (
    MpesaPaymentAlreadyInProgressError,
    MpesaPaymentInitiationError,
    initiate_mpesa_payment,
)
from app.services.mpesa_stk import (
    MpesaSTKClient,
    MpesaSTKConfigurationError,
)
from app.services.mpesa_transaction_status import (
    MpesaTransactionStatusClient,
    MpesaTransactionStatusConfigurationError,
    MpesaTransactionStatusError,
)
from app.services.mpesa_transaction_status_service import (
    MpesaTransactionStatusAlreadyPendingError,
    MpesaTransactionStatusPaymentNotEligibleError,
    MpesaTransactionStatusPaymentNotFoundError,
    request_mpesa_transaction_status,
)
from app.services.payment_service import (
    PaymentAuthorizationError,
    PaymentConfigurationError,
    PaymentIdempotencyConflictError,
    PaymentPlanUnavailableError,
)
from app.services.mpesa_callback_service import (
    MpesaCallbackConflictError,
    MpesaCallbackMismatchError,
    MpesaCallbackPaymentNotFoundError,
    process_mpesa_callback,
)
from app.services.mpesa_transaction_status_callback_service import (
    MpesaTransactionStatusCallbackConflictError,
    MpesaTransactionStatusCallbackMismatchError,
    MpesaTransactionStatusCheckNotFoundError,
    process_mpesa_transaction_status_callback,
)
from app.services.mpesa_transaction_status_callback_inbox_service import (
    persist_mpesa_transaction_status_callback,
)
from app.services.mpesa_payment_reconciliation import (
    reconcile_verified_mpesa_payment,
)
from app.models.invoice import Invoice
from app.schemas.payment import (
    PaymentDetailResponse,
    PaymentHistoryResponse,
    InvoiceResponse,
)

router = APIRouter(prefix="/payments", tags=["Payments"])


def _payment_response(payment: Payment) -> dict:
    return {
        "id": payment.id,
        "plan_id": payment.plan_id,
        "status": payment.status,
        "provider": payment.provider,
        "billing_interval": payment.billing_interval,
        "currency": payment.currency,
        "amount": payment.amount,
        "created_at": payment.created_at,
        "checkout_request_id": payment.checkout_request_id,
        "merchant_request_id": payment.merchant_request_id,
    }


def _find_existing_payment(
    db: Session,
    organization_id,
    idempotency_key: str,
):
    return db.scalar(
        select(Payment).where(
            Payment.organization_id == organization_id,
            Payment.idempotency_key == idempotency_key,
        )
    )


def _create_stk_client() -> tuple[MpesaOAuthClient, MpesaSTKClient]:
    oauth_client = MpesaOAuthClient()

    try:
        stk_client = MpesaSTKClient(oauth_client=oauth_client)
    except Exception:
        oauth_client.close()
        raise

    return oauth_client, stk_client


def _create_transaction_status_client(
) -> tuple[MpesaOAuthClient, MpesaTransactionStatusClient]:
    oauth_client = MpesaOAuthClient()

    try:
        transaction_status_client = MpesaTransactionStatusClient(
            oauth_client=oauth_client,
        )
    except Exception:
        oauth_client.close()
        raise

    return oauth_client, transaction_status_client


@router.post(
    "/initiate",
    response_model=PaymentInitiationResponse,
    status_code=status.HTTP_201_CREATED,
)
def initiate_payment(
    payload: PaymentInitiationRequest,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=1,
        max_length=100,
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not settings.mpesa_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="M-Pesa payments are currently unavailable.",
        )

    oauth_client = None
    stk_client = None

    try:
        oauth_client, stk_client = _create_stk_client()

        payment = initiate_mpesa_payment(
            db,
            current_user=current_user,
            plan_id=payload.plan_id,
            billing_interval=payload.billing_interval,
            idempotency_key=idempotency_key,
            phone_number=payload.phone_number,
            stk_client=stk_client,
        )

        return _payment_response(payment)

    except PaymentAuthorizationError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc

    except PaymentPlanUnavailableError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    except PaymentConfigurationError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    except (
        MpesaOAuthConfigurationError,
        MpesaSTKConfigurationError,
    ) as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="M-Pesa payment configuration is unavailable.",
        ) from exc

    except PaymentIdempotencyConflictError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    except MpesaPaymentAlreadyInProgressError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    except MpesaPaymentInitiationError as exc:
        payment = _find_existing_payment(
            db,
            current_user.organization_id,
            idempotency_key.strip(),
        )

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "message": (
                    "The M-Pesa request outcome is uncertain. "
                    "Do not initiate another payment. Check this payment "
                    "before attempting another request."
                ),
                "payment_id": str(payment.id) if payment else None,
                "status": payment.status if payment else "unknown",
            },
        ) from exc

    finally:
        if stk_client is not None:
            stk_client.close()

        if oauth_client is not None:
            oauth_client.close()


@router.post("/{payment_id}/mpesa/transaction-status")
def request_payment_transaction_status(
    payment_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Request independent Daraja verification for an organization's payment."""

    if not settings.mpesa_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="M-Pesa payments are currently unavailable.",
        )

    # Enforce tenant ownership before invoking the provider.
    payment = db.scalar(
        select(Payment).where(
            Payment.id == payment_id,
            Payment.organization_id == current_user.organization_id,
        )
    )

    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment was not found.",
        )

    oauth_client = None
    transaction_status_client = None

    try:
        oauth_client, transaction_status_client = (
            _create_transaction_status_client()
        )

        status_check = request_mpesa_transaction_status(
            db,
            payment_id,
            transaction_status_client,
        )

        return {
            "id": status_check.id,
            "payment_id": status_check.payment_id,
            "transaction_id": status_check.transaction_id,
            "status": status_check.status,
            "created_at": status_check.created_at,
        }

    except MpesaTransactionStatusPaymentNotFoundError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment was not found.",
        ) from exc

    except MpesaTransactionStatusPaymentNotEligibleError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    except MpesaTransactionStatusAlreadyPendingError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    except (
        MpesaOAuthError,
        MpesaTransactionStatusError,
        MpesaOAuthConfigurationError,
        MpesaTransactionStatusConfigurationError,
    ) as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="M-Pesa transaction verification is temporarily unavailable.",
        ) from exc

    finally:
        if transaction_status_client is not None:
            transaction_status_client.close()

        if oauth_client is not None:
            oauth_client.close()


@router.post("/mpesa/callback")
def mpesa_callback(
    payload: MpesaCallbackRequest,
    db: Session = Depends(get_db),
):
    callback = payload.body.stk_callback

    try:
        process_mpesa_callback(db, callback)

    except MpesaCallbackPaymentNotFoundError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment matching callback was not found.",
        ) from exc

    except MpesaCallbackMismatchError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    except MpesaCallbackConflictError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return {
        "ResultCode": 0,
        "ResultDesc": "Accepted",
    }


@router.post("/mpesa/transaction-status/callback")
def mpesa_transaction_status_callback(
    payload: MpesaTransactionStatusCallbackRequest,
    db: Session = Depends(get_db),
):
    # Persist the raw callback before attempting business processing.
    # This protects callbacks that arrive before conversation IDs are saved.
    try:
        persist_mpesa_transaction_status_callback(
            db,
            payload.result,
        )
    except Exception:
        # Do not acknowledge a callback that was not durably stored.
        db.rollback()
        raise

    try:
        status_check = process_mpesa_transaction_status_callback(
            db,
            payload.result,
        )
    

        if status_check.status == "succeeded":
            reconcile_verified_mpesa_payment(
                db,
                status_check.payment_id,
            )

    except MpesaTransactionStatusCheckNotFoundError:
        # The callback is safely stored. It can be retried internally once
        # the matching transaction-status request has been persisted.
        db.rollback()

        return {
            "ResultCode": 0,
            "ResultDesc": "Accepted",
        }

    except MpesaTransactionStatusCallbackMismatchError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    except MpesaTransactionStatusCallbackConflictError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return {
        "ResultCode": 0,
        "ResultDesc": "Accepted",
    }


def _require_billing_owner(current_user: User) -> None:
    if current_user.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only organization owners can access billing records.",
        )


@router.get(
    "/history",
    response_model=PaymentHistoryResponse,
)
def get_payment_history(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_billing_owner(current_user)

    base_query = select(Payment).where(
        Payment.organization_id == current_user.organization_id
    )

    total = db.scalar(
        select(func.count()).select_from(
            base_query.subquery()
        )
    ) or 0

    payments = db.scalars(
        base_query
        .order_by(Payment.created_at.desc(), Payment.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    return {
        "items": [
            {
                "id": payment.id,
                "plan_id": payment.plan_id,
                "status": payment.status,
                "provider": payment.provider,
                "billing_interval": payment.billing_interval,
                "currency": payment.currency,
                "amount": payment.amount,
                "provider_reference": payment.provider_reference,
                "created_at": payment.created_at,
            }
            for payment in payments
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get(
    "/{payment_id}/invoice",
    response_model=InvoiceResponse,
)
def get_payment_invoice(
    payment_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_billing_owner(current_user)

    payment = db.scalar(
        select(Payment).where(
            Payment.id == payment_id,
            Payment.organization_id == current_user.organization_id,
        )
    )

    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment was not found.",
        )

    if payment.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An invoice is only available for completed payments.",
        )

    invoice = db.scalar(
        select(Invoice).where(
            Invoice.payment_id == payment.id,
            Invoice.organization_id == current_user.organization_id,
        )
    )

    if invoice is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invoice was not found.",
        )

    return invoice


@router.get(
    "/{payment_id}",
    response_model=PaymentDetailResponse,
)
def get_payment_details(
    payment_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_billing_owner(current_user)

    payment = db.scalar(
        select(Payment).where(
            Payment.id == payment_id,
            Payment.organization_id == current_user.organization_id,
        )
    )

    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment was not found.",
        )

    return {
        "id": payment.id,
        "plan_id": payment.plan_id,
        "status": payment.status,
        "provider": payment.provider,
        "billing_interval": payment.billing_interval,
        "currency": payment.currency,
        "amount": payment.amount,
        "provider_reference": payment.provider_reference,
        "created_at": payment.created_at,
        "subscription_id": payment.subscription_id,
        "failure_reason": payment.failure_reason,
        "updated_at": payment.updated_at,
    }
