import hashlib
import hmac
import json
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.config import get_settings
from app.db.models import Payment
from app.domain.enums import Currency, PaymentStatus
from app.integrations.webhook import build_payload


def make_payment(status: PaymentStatus = PaymentStatus.SUCCEEDED) -> Payment:
    return Payment(
        id=uuid4(),
        amount=Decimal("1500.00"),
        currency=Currency.RUB,
        description="Order #42",
        metadata_={"order_id": 42},
        status=status,
        idempotency_key="key",
        request_hash="0" * 64,
        webhook_url="http://example.com/hook",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
        processed_at=datetime.now(UTC),
    )


def test_payload_shape() -> None:
    body, headers = build_payload(make_payment())
    payload = json.loads(body)
    assert payload["event"] == "payment.succeeded"
    assert payload["amount"] == "1500.00"
    assert payload["currency"] == "RUB"
    assert headers["Content-Type"] == "application/json"
    assert headers["X-Webhook-Id"].endswith(":succeeded")


def test_payload_failed_event() -> None:
    body, _ = build_payload(make_payment(PaymentStatus.FAILED))
    assert json.loads(body)["event"] == "payment.failed"


def test_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.integrations.webhook.get_settings", get_settings)
    monkeypatch.setenv("WEBHOOK_SECRET", "whsec")
    get_settings.cache_clear()
    try:
        body, headers = build_payload(make_payment())
        timestamp = headers["X-Webhook-Timestamp"]
        expected = hmac.new(b"whsec", f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
        assert headers["X-Webhook-Signature"] == f"sha256={expected}"
    finally:
        monkeypatch.setenv("WEBHOOK_SECRET", "")
        get_settings.cache_clear()


def test_no_signature_without_secret() -> None:
    _, headers = build_payload(make_payment())
    assert "X-Webhook-Signature" not in headers
    assert "X-Webhook-Timestamp" not in headers
