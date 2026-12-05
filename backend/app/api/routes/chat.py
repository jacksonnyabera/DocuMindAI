from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.embeddings.provider import get_embedding_provider
from app.llm.provider import get_llm_provider
from app.models.user import User
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.rag_service import generate_rag_answer
from app.services.subscription_usage import (
    AIQueryQuotaExceededError,
    SubscriptionUnavailableError,
    check_ai_query_quota,
    get_current_subscription_usage,
)

router = APIRouter(tags=["Chat"])



@router.post("/chat", response_model=ChatResponse)
def chat_endpoint(
    request: ChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Answer questions using documents belonging to the user's organization."""

    try:
        _, plan, usage = get_current_subscription_usage(
            db=db,
            organization_id=current_user.organization_id,
        )

        check_ai_query_quota(
            plan=plan,
            usage=usage,
        )

        result = generate_rag_answer(
            db=db,
            organization_id=current_user.organization_id,
            question=request.question,
            embedding_provider=get_embedding_provider(),
            llm_provider=get_llm_provider(),
            limit=request.limit,
        )

        usage.ai_queries += 1
        db.commit()

        return ChatResponse(**result)

    except AIQueryQuotaExceededError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        )

    except SubscriptionUnavailableError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your organization does not have an active subscription.",
        )

    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        )

    except RuntimeError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The chat service is temporarily unavailable.",
        )

    except Exception:
        db.rollback()
        raise
