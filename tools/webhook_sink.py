import hashlib
import hmac
import json
import os
import time
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI(title="Webhook Sink")
received: list[dict[str, Any]] = []
secret = os.getenv("WEBHOOK_SECRET", "")


@app.post("/payments")
async def receive(
    request: Request,
    x_webhook_timestamp: str | None = Header(default=None),
    x_webhook_signature: str | None = Header(default=None),
) -> dict[str, Any]:
    body = await request.body()
    if secret:
        expected = (
            "sha256="
            + hmac.new(
                secret.encode(), f"{x_webhook_timestamp}.".encode() + body, hashlib.sha256
            ).hexdigest()
        )
        if not hmac.compare_digest(expected, x_webhook_signature or ""):
            raise HTTPException(status_code=400, detail="invalid signature")
    received.append({"received_at": time.time(), "body": json.loads(body)})
    return {"ok": True}


@app.get("/webhooks")
async def list_webhooks() -> list[dict[str, Any]]:
    return received
