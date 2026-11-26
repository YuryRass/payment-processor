from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import verify_api_key
from app.api.schemas import (
    PaymentCreatedResponse,
    PaymentCreateRequest,
    PaymentDetailResponse,
)
from app.db.session import get_session
from app.services.payments import create_payment, get_payment

api_router = APIRouter(prefix="/api/v1", dependencies=[Depends(verify_api_key)])
health_router = APIRouter()

SessionDep = Annotated[AsyncSession, Depends(get_session)]


@api_router.post(
    "/payments",
    response_model=PaymentCreatedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_payment_view(
    payload: PaymentCreateRequest,
    response: Response,
    idempotency_key: Annotated[str, Header()],
    session: SessionDep,
) -> PaymentCreatedResponse:
    payment, replayed = await create_payment(session, idempotency_key, payload)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return PaymentCreatedResponse(
        payment_id=payment.id, status=payment.status, created_at=payment.created_at
    )


@api_router.get("/payments/{payment_id}", response_model=PaymentDetailResponse)
async def get_payment_view(
    payment_id: UUID,
    session: SessionDep,
) -> PaymentDetailResponse:
    payment = await get_payment(session, payment_id)
    return PaymentDetailResponse.from_payment(payment)


@health_router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
