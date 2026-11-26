from uuid import UUID

from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Payment
from app.domain.enums import PaymentStatus
from app.domain.exceptions import PaymentNotFoundError
from app.integrations import gateway, webhook


async def process_payment(session: AsyncSession, payment_id: UUID) -> None:
    payment = await session.get(Payment, payment_id)
    if payment is None:
        raise PaymentNotFoundError(f"payment {payment_id} not found")
    await session.commit()

    if payment.status == PaymentStatus.PENDING:
        succeeded = await gateway.process_payment(payment.amount, payment.currency)
        new_status = PaymentStatus.SUCCEEDED if succeeded else PaymentStatus.FAILED
        await session.execute(
            update(Payment)
            .where(Payment.id == payment.id, Payment.status == PaymentStatus.PENDING)
            .values(status=new_status, processed_at=func.now())
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        await session.refresh(payment)

    if payment.status != PaymentStatus.PENDING and payment.webhook_delivered_at is None:
        await webhook.send(payment)
        await session.execute(
            update(Payment)
            .where(Payment.id == payment.id, Payment.webhook_delivered_at.is_(None))
            .values(webhook_delivered_at=func.now())
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        await session.refresh(payment)
