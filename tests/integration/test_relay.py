import asyncio
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import OutboxMessage
from app.outbox import relay


@pytest.fixture
def published(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    sent: list[Any] = []

    async def fake_publish(payload: Any, **kwargs: Any) -> None:
        sent.append(payload)

    monkeypatch.setattr(relay.broker, "publish", fake_publish)
    return sent


@pytest.fixture
def relay_sessions(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.integration.conftest import TestSession

    monkeypatch.setattr(relay, "session_factory", TestSession)


async def add_outbox_row(session: AsyncSession, payment_id: str) -> None:
    session.add(OutboxMessage(event_type="payment.created", payload={"payment_id": payment_id}))
    await session.commit()


async def test_publishes_and_marks_published(
    session: AsyncSession,
    published: list[Any],
    relay_sessions: None,
) -> None:
    payment_id = str(uuid4())
    await add_outbox_row(session, payment_id)

    count = await relay.publish_batch(10)
    assert count == 1
    assert published == [{"payment_id": payment_id}]

    async with relay.session_factory() as s:
        row = (await s.execute(select(OutboxMessage))).scalar_one()
        assert row.published_at is not None


async def test_skips_already_published(
    session: AsyncSession,
    published: list[Any],
    relay_sessions: None,
) -> None:
    await add_outbox_row(session, str(uuid4()))
    await relay.publish_batch(10)
    assert await relay.publish_batch(10) == 0
    assert len(published) == 1


async def test_skip_locked_row_not_processed_twice(
    session: AsyncSession,
    published: list[Any],
    relay_sessions: None,
) -> None:
    payment_id = str(uuid4())
    await add_outbox_row(session, payment_id)

    async with relay.session_factory() as holder:
        await holder.execute(
            select(OutboxMessage)
            .where(OutboxMessage.payload["payment_id"].astext == payment_id)
            .with_for_update()
        )
        count = await relay.publish_batch(10)
        assert count == 0
        assert published == []


async def test_record_failure_increments_attempts(
    session: AsyncSession, relay_sessions: None
) -> None:
    await add_outbox_row(session, str(uuid4()))
    await relay.record_failure(ConnectionError("broker down"))
    async with relay.session_factory() as s:
        row = (await s.execute(select(OutboxMessage))).scalar_one()
        assert row.attempts == 1
        assert row.last_error == "broker down"
        assert row.published_at is None


async def test_parallel_relays_single_publish(
    session: AsyncSession, published: list[Any], relay_sessions: None
) -> None:
    for _ in range(5):
        await add_outbox_row(session, str(uuid4()))

    total = sum(await asyncio.gather(*(relay.publish_batch(10) for _ in range(3))))
    assert total == 5
    assert len(published) == 5
