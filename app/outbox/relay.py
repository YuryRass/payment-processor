import asyncio
import contextlib
import logging

from sqlalchemy import func, select, update

from app.config import get_settings
from app.db.models import OutboxMessage
from app.db.session import session_factory
from app.messaging import topology
from app.messaging.broker import broker

logger = logging.getLogger("outbox.relay")


async def publish_batch(batch_size: int) -> int:
    async with session_factory() as session:
        result = await session.execute(
            select(OutboxMessage)
            .where(OutboxMessage.published_at.is_(None))
            .order_by(OutboxMessage.id)
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
        rows = result.scalars().all()
        if not rows:
            return 0
        for row in rows:
            await broker.publish(
                row.payload,
                exchange=topology.payments_exchange,
                routing_key=topology.PAYMENTS_ROUTING_KEY,
            )
        for row in rows:
            row.published_at = func.now()
        await session.commit()
        return len(rows)


async def record_failure(error: Exception) -> None:
    async with session_factory() as session:
        await session.execute(
            update(OutboxMessage)
            .where(OutboxMessage.published_at.is_(None))
            .values(attempts=OutboxMessage.attempts + 1, last_error=str(error)[:1024])
        )
        await session.commit()


async def run() -> None:
    settings = get_settings()
    poll_interval = settings.outbox_poll_interval_seconds
    backoff = poll_interval

    connection = await broker.connect()
    channel = await connection.channel()
    await topology.declare_topology(
        channel, settings.retry_base_delay_seconds, settings.retry_max_attempts
    )

    logger.info("outbox relay started")
    try:
        while True:
            try:
                published = await publish_batch(settings.outbox_batch_size)
                backoff = poll_interval
                if published == 0:
                    await asyncio.sleep(poll_interval)
                else:
                    logger.info("published %d events", published)
            except Exception as exc:
                logger.exception("outbox publish failed")
                with contextlib.suppress(Exception):
                    await record_failure(exc)
                backoff = min(backoff * 2, settings.outbox_max_backoff_seconds)
                await asyncio.sleep(backoff)
    finally:
        await broker.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
