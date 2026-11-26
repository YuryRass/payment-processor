import asyncio
from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.main import app
from app.api.schemas import PaymentCreateRequest
from app.db.models import OutboxMessage, Payment
from app.db.session import get_session
from app.services.payments import create_payment
from tests.integration.conftest import TestSession

API_KEY = "test-api-key"
HEADERS = {"X-API-Key": API_KEY, "Idempotency-Key": "test-key-1"}
BODY = {
    "amount": "1500.00",
    "currency": "RUB",
    "description": "Order #42",
    "metadata": {"order_id": 42},
    "webhook_url": "http://webhook-sink:9000/payments",
}


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    async def override_session() -> AsyncIterator[AsyncSession]:
        async with TestSession() as s:
            yield s

    app.dependency_overrides[get_session] = override_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


async def test_create_payment_returns_202(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/payments", json=BODY, headers=HEADERS)
    assert response.status_code == 202
    data = response.json()
    UUID(data["payment_id"])
    assert data["status"] == "pending"
    assert data["created_at"]


async def test_create_payment_persists_outbox(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await client.post("/api/v1/payments", json=BODY, headers=HEADERS)
    count = await session.scalar(select(func.count()).select_from(OutboxMessage))
    assert count == 1


async def test_replay_returns_same_payment(client: httpx.AsyncClient) -> None:
    first = await client.post("/api/v1/payments", json=BODY, headers=HEADERS)
    second = await client.post("/api/v1/payments", json=BODY, headers=HEADERS)
    assert second.status_code == 202
    assert second.headers["Idempotent-Replayed"] == "true"
    assert second.json()["payment_id"] == first.json()["payment_id"]


async def test_same_key_different_body_conflict(client: httpx.AsyncClient) -> None:
    await client.post("/api/v1/payments", json=BODY, headers=HEADERS)
    conflicting = {**BODY, "amount": "999.00"}
    response = await client.post("/api/v1/payments", json=conflicting, headers=HEADERS)
    assert response.status_code == 409


async def test_missing_idempotency_key_422(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/payments", json=BODY, headers={"X-API-Key": API_KEY})
    assert response.status_code == 422


async def test_invalid_amount_422(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/payments",
        json={**BODY, "amount": "-1"},
        headers=HEADERS,
    )
    assert response.status_code == 422


async def test_missing_api_key_422(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/payments", json=BODY, headers={"Idempotency-Key": "k"})
    assert response.status_code == 422


async def test_wrong_api_key_401(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/payments",
        json=BODY,
        headers={"X-API-Key": "wrong", "Idempotency-Key": "k"},
    )
    assert response.status_code == 401


async def test_get_payment(client: httpx.AsyncClient) -> None:
    created = (await client.post("/api/v1/payments", json=BODY, headers=HEADERS)).json()
    response = await client.get(f"/api/v1/payments/{created['payment_id']}", headers=HEADERS)
    assert response.status_code == 200
    data = response.json()
    assert data["amount"] == "1500.00"
    assert data["currency"] == "RUB"
    assert data["status"] == "pending"
    assert data["idempotency_key"] == "test-key-1"
    assert data["metadata"] == {"order_id": 42}
    assert data["webhook_url"].startswith("http://webhook-sink")
    assert data["processed_at"] is None


async def test_get_missing_payment_404(client: httpx.AsyncClient) -> None:
    response = await client.get(
        "/api/v1/payments/00000000-0000-0000-0000-000000000000",
        headers=HEADERS,
    )
    assert response.status_code == 404


async def test_concurrent_creates_single_payment(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    data = PaymentCreateRequest(**BODY)

    async def create(i: int) -> None:
        async with TestSession() as s:
            await create_payment(s, "race-key", data)

    await asyncio.gather(*(create(i) for i in range(10)))
    count = await session.scalar(
        select(func.count()).select_from(Payment).where(Payment.idempotency_key == "race-key")
    )
    assert count == 1
