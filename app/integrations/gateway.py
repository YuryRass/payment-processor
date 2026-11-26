import asyncio
import random
from decimal import Decimal

from app.config import get_settings


async def process_payment(amount: Decimal, currency: str) -> bool:
    settings = get_settings()
    delay = random.uniform(settings.gateway_min_delay_seconds, settings.gateway_max_delay_seconds)
    await asyncio.sleep(delay)
    return random.random() < settings.gateway_success_rate
