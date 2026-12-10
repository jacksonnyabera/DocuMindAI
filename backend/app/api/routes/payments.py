from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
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
from app.services.mpesa_oauth import (
    MpesaOAuthClient,
    MpesaOAuthConfigurationError,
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
from app.services.payment_service import (
    PaymentAuthorizationError,
    PaymentConfigurationError,
    PaymentIdempotencyConflictError,
    PaymentPlanUnavailableError,
)
from app.schemas.mpesa_callback import (
    MpesaCallbackRequest,
    MpesaTransactionStatusCallbackRequest,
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
    try:
        process_mpesa_transaction_status_callback(
            db,
            payload.result,
        )

    except MpesaTransactionStatusCheckNotFoundError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transaction status request matching callback was not found.",
        ) from exc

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
