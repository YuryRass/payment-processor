from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.api.schemas import PaymentCreateRequest
from app.services.payments import _request_hash


def make_request(**overrides) -> PaymentCreateRequest:
    data = {
        "amount": Decimal("100.00"),
        "currency": "RUB",
        "description": "test",
        "metadata": {"order_id": 42},
        "webhook_url": "http://example.com/hook",
    }
    data.update(overrides)
    return PaymentCreateRequest(**data)


def test_amount_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        make_request(amount=Decimal("0"))
    with pytest.raises(ValidationError):
        make_request(amount=Decimal("-5.00"))


def test_amount_max_two_decimals() -> None:
    with pytest.raises(ValidationError):
        make_request(amount=Decimal("10.999"))
    assert make_request(amount=Decimal("10.99")).amount == Decimal("10.99")


def test_rejects_non_finite_amount() -> None:
    with pytest.raises(ValidationError):
        make_request(amount=Decimal("inf"))


def test_currency_restricted() -> None:
    with pytest.raises(ValidationError):
        make_request(currency="GBP")
    assert make_request(currency="USD").currency == "USD"


def test_metadata_defaults_to_empty_dict() -> None:
    request = PaymentCreateRequest(
        amount=Decimal("1.00"),
        currency="RUB",
        webhook_url="http://example.com/hook",
    )
    assert request.metadata == {}


def test_request_hash_normalized() -> None:
    assert _request_hash(make_request(amount=Decimal("100"))) == _request_hash(
        make_request(amount=Decimal("100.00"))
    )
    assert _request_hash(make_request(amount=Decimal("100.0"))) == _request_hash(
        make_request(amount=Decimal("100.00"))
    )


def test_request_hash_metadata_key_order_ignored() -> None:
    assert _request_hash(make_request(metadata={"a": 1, "b": 2})) == _request_hash(
        make_request(metadata={"b": 2, "a": 1})
    )


def test_request_hash_differs_for_different_body() -> None:
    assert _request_hash(make_request()) != _request_hash(make_request(description="other"))
