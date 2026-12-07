from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.models.payment import Payment
from app.models.user import User
from app.schemas.payment import (
    PaymentInitiationRequest,
    PaymentInitiationResponse,
)
from app.services.payment_service import (
    PaymentAuthorizationError,
    PaymentConfigurationError,
    PaymentIdempotencyConflictError,
    PaymentPlanUnavailableError,
    create_pending_payment,
)


router = APIRouter(
    prefix="/payments",
    tags=["Payments"],
)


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
    }


def _is_idempotency_unique_violation(exc: IntegrityError) -> bool:
    """Return True only for the payment idempotency unique constraint."""

    diagnostic = getattr(exc.orig, "diag", None)

    if (
        getattr(diagnostic, "constraint_name", None)
        == "uq_payments_organization_idempotency_key"
    ):
        return True

    # SQLite compatibility for tests.
    return (
        "UNIQUE constraint failed: "
        "payments.organization_id, payments.idempotency_key"
    ) in str(exc.orig)


def _find_existing_payment(
    db: Session,
    organization_id: UUID,
    idempotency_key: str,
) -> Payment | None:
    return db.scalar(
        select(Payment).where(
            Payment.organization_id == organization_id,
            Payment.idempotency_key == idempotency_key,
        )
    )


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
    try:
        payment = create_pending_payment(
            db,
            current_user=current_user,
            plan_id=payload.plan_id,
            billing_interval=payload.billing_interval,
            idempotency_key=idempotency_key,
        )

        response = _payment_response(payment)
        db.commit()

        return response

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

    except PaymentIdempotencyConflictError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    except IntegrityError as exc:
        db.rollback()

        if not _is_idempotency_unique_violation(exc):
            raise

        existing_payment = _find_existing_payment(
            db,
            current_user.organization_id,
            idempotency_key.strip(),
        )

        if existing_payment is not None:
            same_intent = (
                existing_payment.plan_id == payload.plan_id
                and existing_payment.billing_interval == payload.billing_interval
                and existing_payment.provider == "mpesa"
            )

            if same_intent:
                return _payment_response(existing_payment)

            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This idempotency key has already been used for another payment.",
            ) from exc

        raise
