from uuid import UUID

from pydantic import BaseModel


class PaymentCreated(BaseModel):
    payment_id: UUID
