import asyncio
import logging
import time

from faststream import FastStream
from faststream.middlewares.acknowledgement.config import AckPolicy
from faststream.rabbit import RabbitMessage
from pydantic import ValidationError

from app.config import get_settings
from app.db.session import session_factory
from app.domain.exceptions import PaymentNotFoundError
from app.messaging import topology
from app.messaging.broker import broker
from app.messaging.events import PaymentCreated
from app.messaging.topology import DLQ_ROUTING_KEY, dlx_exchange, retry_exchange, retry_queue_name
from app.services import processing

logger = logging.getLogger("consumer")


def _attempt(message: RabbitMessage) -> int:
    raw = (message.headers or {}).get("x-attempt", 1)
    return int(raw)


async def _publish_to_dlq(message: RabbitMessage, error: Exception) -> None:
    headers = dict(message.headers or {})
    headers["x-last-error"] = str(error)[:1024]
    headers["x-dead-lettered-at"] = str(int(time.time() * 1000))
    await broker.publish(
        message.body,
        exchange=dlx_exchange,
        routing_key=DLQ_ROUTING_KEY,
        headers=headers,
    )
    logger.warning("message moved to DLQ after failure: %s", error)


async def _publish_to_retry(message: RabbitMessage, failed_attempt: int) -> None:
    settings = get_settings()
    headers = dict(message.headers or {})
    headers["x-attempt"] = failed_attempt + 1
    await broker.publish(
        message.body,
        exchange=retry_exchange,
        routing_key=retry_queue_name(failed_attempt, settings.retry_base_delay_seconds),
        headers=headers,
    )
    logger.info(
        "attempt %d/%d failed, retry in %dms",
        failed_attempt,
        settings.retry_max_attempts,
        topology.retry_delay_ms(failed_attempt, settings.retry_base_delay_seconds),
    )


@broker.subscriber(topology.payments_queue, topology.payments_exchange, ack_policy=AckPolicy.MANUAL)
async def handle_payment_created(message: RabbitMessage) -> None:
    settings = get_settings()
    attempt = _attempt(message)
    try:
        event = PaymentCreated.model_validate_json(message.body)
    except ValidationError:
        logger.warning("invalid message rejected: %r", message.body)
        await message.reject()
        return

    try:
        async with session_factory() as session:
            await processing.process_payment(session, event.payment_id)
    except Exception as exc:
        if isinstance(exc, PaymentNotFoundError) or attempt >= settings.retry_max_attempts:
            await _publish_to_dlq(message, exc)
        else:
            await _publish_to_retry(message, attempt)
        await message.ack()
    else:
        await message.ack()
        logger.info("payment %s processed on attempt %d", event.payment_id, attempt)


async def declare_topology_hook() -> None:
    settings = get_settings()
    connection = await broker.connect()
    channel = await connection.channel()
    await topology.declare_topology(
        channel, settings.retry_base_delay_seconds, settings.retry_max_attempts
    )
    logger.info("topology declared")


app = FastStream(broker, on_startup=[declare_topology_hook])

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(app.run())
