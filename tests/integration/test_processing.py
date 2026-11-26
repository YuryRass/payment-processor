from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Payment
from app.domain.enums import Currency, PaymentStatus
from app.domain.exceptions import PaymentNotFoundError
from app.services import processing


def make_payment() -> Payment:
    return Payment(
        amount=Decimal("10.00"),
        currency=Currency.USD,
        description=None,
        metadata_={},
        status=PaymentStatus.PENDING,
        idempotency_key=uuid4().hex,
        request_hash="0" * 64,
        webhook_url="http://sink.test/hook",
    )


@pytest.fixture
def gateway_calls(monkeypatch: pytest.MonkeyPatch) -> list[Decimal]:
    calls: list[Decimal] = []

    async def fake_process(amount: Decimal, currency: str) -> bool:
        calls.append(amount)
        return True

    monkeypatch.setattr("app.integrations.gateway.process_payment", fake_process)
    return calls


@pytest.fixture
def webhook_calls(
    monkeypatch: pytest.MonkeyPatch, payment_statuses: list[str] | None = None
) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    async def fake_send(payment: Payment) -> None:
        calls.append((str(payment.id), payment.status.value))

    monkeypatch.setattr("app.integrations.webhook.send", fake_send)
    return calls


@pytest.fixture
async def pending_payment(session: AsyncSession) -> Payment:
    payment = make_payment()
    session.add(payment)
    await session.commit()
    await session.refresh(payment)
    return payment


async def test_processes_pending_payment(
    session: AsyncSession,
    pending_payment: Payment,
    gateway_calls: list[Decimal],
    webhook_calls: list[tuple[str, str]],
) -> None:
    await processing.process_payment(session, pending_payment.id)
    await session.refresh(pending_payment)
    assert pending_payment.status == PaymentStatus.SUCCEEDED
    assert pending_payment.processed_at is not None
    assert pending_payment.webhook_delivered_at is not None
    assert gateway_calls == [Decimal("10.00")]
    assert webhook_calls == [(str(pending_payment.id), "succeeded")]


async def test_gateway_failure_is_business_outcome(
    session: AsyncSession,
    pending_payment: Payment,
    gateway_calls: list[Decimal],
    webhook_calls: list[tuple[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_process(amount: Decimal, currency: str) -> bool:
        return False

    monkeypatch.setattr("app.integrations.gateway.process_payment", fake_process)
    await processing.process_payment(session, pending_payment.id)
    await session.refresh(pending_payment)
    assert pending_payment.status == PaymentStatus.FAILED
    assert webhook_calls == [(str(pending_payment.id), "failed")]


async def test_redelivery_skips_gateway_and_webhook(
    session: AsyncSession,
    pending_payment: Payment,
    gateway_calls: list[Decimal],
    webhook_calls: list[tuple[str, str]],
) -> None:
    await processing.process_payment(session, pending_payment.id)
    await processing.process_payment(session, pending_payment.id)
    assert len(gateway_calls) == 1
    assert len(webhook_calls) == 1


async def test_processed_payment_without_webhook_gets_webhook(
    session: AsyncSession,
    pending_payment: Payment,
    gateway_calls: list[Decimal],
    webhook_calls: list[tuple[str, str]],
) -> None:
    pending_payment.status = PaymentStatus.SUCCEEDED
    pending_payment.processed_at = pending_payment.created_at
    await session.commit()

    await processing.process_payment(session, pending_payment.id)
    await session.refresh(pending_payment)
    assert pending_payment.webhook_delivered_at is not None
    assert gateway_calls == []
    assert len(webhook_calls) == 1


async def test_missing_payment_raises(
    session: AsyncSession,
    gateway_calls: list[Decimal],
    webhook_calls: list[tuple[str, str]],
) -> None:
    with pytest.raises(PaymentNotFoundError):
        await processing.process_payment(session, uuid4())
    assert gateway_calls == []
    assert webhook_calls == []
