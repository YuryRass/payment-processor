import aio_pika
from faststream.rabbit import ExchangeType, RabbitExchange, RabbitQueue
from faststream.rabbit.schemas.queue import QueueType, QuorumQueueArgs

PAYMENTS_EXCHANGE = "payments"
PAYMENTS_QUEUE = "payments.new"
PAYMENTS_ROUTING_KEY = "payments.new"

DLX_EXCHANGE = "payments.dlx"
DLQ_QUEUE = "payments.new.dlq"
DLQ_ROUTING_KEY = "payments.new.dlq"

RETRY_EXCHANGE = "payments.retry"

MAIN_QUEUE_ARGS: QuorumQueueArgs = {
    "x-dead-letter-exchange": DLX_EXCHANGE,
    "x-dead-letter-routing-key": DLQ_ROUTING_KEY,
}


def retry_delay_ms(attempt: int, base_delay_seconds: float) -> int:
    return int(base_delay_seconds * 1000 * 2 ** (attempt - 1))


def retry_queue_name(attempt: int, base_delay_seconds: float) -> str:
    return f"{PAYMENTS_QUEUE}.retry.{retry_delay_ms(attempt, base_delay_seconds)}ms"


payments_exchange = RabbitExchange(PAYMENTS_EXCHANGE, type=ExchangeType.DIRECT, durable=True)
dlx_exchange = RabbitExchange(DLX_EXCHANGE, type=ExchangeType.DIRECT, durable=True)
retry_exchange = RabbitExchange(RETRY_EXCHANGE, type=ExchangeType.DIRECT, durable=True)

payments_queue = RabbitQueue(
    PAYMENTS_QUEUE,
    queue_type=QueueType.QUORUM,
    durable=True,
    routing_key=PAYMENTS_ROUTING_KEY,
    arguments=MAIN_QUEUE_ARGS,
)


async def declare_topology(
    channel: aio_pika.abc.AbstractChannel,
    base_delay_seconds: float,
    max_attempts: int,
) -> None:
    payments = await channel.declare_exchange(
        PAYMENTS_EXCHANGE, aio_pika.ExchangeType.DIRECT, durable=True
    )
    dlx = await channel.declare_exchange(DLX_EXCHANGE, aio_pika.ExchangeType.DIRECT, durable=True)
    retry = await channel.declare_exchange(
        RETRY_EXCHANGE, aio_pika.ExchangeType.DIRECT, durable=True
    )

    dlq = await channel.declare_queue(DLQ_QUEUE, durable=True, arguments={"x-queue-type": "quorum"})
    await dlq.bind(dlx, routing_key=DLQ_ROUTING_KEY)

    main_queue = await channel.declare_queue(
        PAYMENTS_QUEUE,
        durable=True,
        arguments={
            "x-queue-type": "quorum",
            "x-dead-letter-exchange": DLX_EXCHANGE,
            "x-dead-letter-routing-key": DLQ_ROUTING_KEY,
        },
    )
    await main_queue.bind(payments, routing_key=PAYMENTS_ROUTING_KEY)

    for attempt in range(1, max_attempts):
        delay_ms = retry_delay_ms(attempt, base_delay_seconds)
        queue = await channel.declare_queue(
            retry_queue_name(attempt, base_delay_seconds),
            durable=True,
            arguments={
                "x-queue-type": "quorum",
                "x-message-ttl": delay_ms,
                "x-dead-letter-exchange": PAYMENTS_EXCHANGE,
                "x-dead-letter-routing-key": PAYMENTS_ROUTING_KEY,
            },
        )
        await queue.bind(retry, routing_key=retry_queue_name(attempt, base_delay_seconds))
