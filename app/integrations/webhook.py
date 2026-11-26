import hashlib
import hmac
import json
import time
from decimal import Decimal

import httpx

from app.config import get_settings
from app.db.models import Payment


def _sign(secret: str, timestamp: str, body: bytes) -> str:
    digest = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def build_payload(payment: Payment) -> tuple[bytes, dict[str, str]]:
    payload = {
        "event": f"payment.{payment.status.value}",
        "payment_id": str(payment.id),
        "status": payment.status.value,
        "amount": str(payment.amount.quantize(Decimal("0.01"))),
        "currency": payment.currency.value,
        "metadata": payment.metadata_,
        "processed_at": (payment.processed_at.isoformat() if payment.processed_at else None),
    }
    body = json.dumps(payload).encode()
    headers = {
        "Content-Type": "application/json",
        "X-Webhook-Id": f"{payment.id}:{payment.status.value}",
    }
    secret = get_settings().webhook_secret
    if secret:
        timestamp = str(int(time.time()))
        headers["X-Webhook-Timestamp"] = timestamp
        headers["X-Webhook-Signature"] = _sign(secret, timestamp, body)
    return body, headers


async def send(payment: Payment) -> None:
    settings = get_settings()
    body, headers = build_payload(payment)
    async with httpx.AsyncClient(
        timeout=settings.webhook_timeout_seconds, follow_redirects=False
    ) as client:
        response = await client.post(payment.webhook_url, content=body, headers=headers)
        response.raise_for_status()
