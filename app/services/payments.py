import hashlib
import json
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import PaymentCreateRequest
from app.db.models import OutboxMessage, Payment
from app.domain.enums import PaymentStatus
from app.domain.exceptions import IdempotencyKeyConflictError, PaymentNotFoundError


def _request_hash(data: PaymentCreateRequest) -> str:
    body = {
        "amount": format(data.amount.normalize(), "f"),
        "currency": data.currency.value,
        "description": data.description,
        "metadata": data.metadata,
        "webhook_url": str(data.webhook_url),
    }
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


async def create_payment(
    session: AsyncSession, idempotency_key: str, data: PaymentCreateRequest
) -> tuple[Payment, bool]:
    request_hash = _request_hash(data)
    stmt = (
        insert(Payment)
        .values(
            amount=data.amount.quantize(Decimal("0.01")),
            currency=data.currency,
            description=data.description,
            metadata_=data.metadata,
            status=PaymentStatus.PENDING,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            webhook_url=str(data.webhook_url),
        )
        .on_conflict_do_nothing(index_elements=[Payment.idempotency_key])
        .returning(Payment.id)
    )
    result = await session.execute(stmt)
    row = result.first()
    if row is None:
        existing = await session.scalar(
            select(Payment).where(Payment.idempotency_key == idempotency_key)
        )
        if existing is None or existing.request_hash != request_hash:
            raise IdempotencyKeyConflictError()
        return existing, True
    payment_id = row[0]
    session.add(
        OutboxMessage(event_type="payment.created", payload={"payment_id": str(payment_id)})
    )
    await session.commit()
    payment = await session.get(Payment, payment_id)
    assert payment is not None
    return payment, False


async def get_payment(session: AsyncSession, payment_id: UUID) -> Payment:
    payment = await session.get(Payment, payment_id)
    if payment is None:
        raise PaymentNotFoundError()
    return payment
