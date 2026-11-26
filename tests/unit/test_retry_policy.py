import pytest

from app.consumer.policy import is_exhausted, is_permanent
from app.domain.exceptions import PaymentNotFoundError
from app.messaging.topology import retry_delay_ms, retry_queue_name


def test_permanent_errors() -> None:
    assert is_permanent(PaymentNotFoundError("x"))
    assert not is_permanent(ValueError("x"))
    assert not is_permanent(ConnectionError("x"))


def test_exhausted() -> None:
    assert is_exhausted(3, 3)
    assert is_exhausted(4, 3)
    assert not is_exhausted(1, 3)
    assert not is_exhausted(2, 3)


def test_exponential_delays() -> None:
    assert retry_delay_ms(1, 2.0) == 2000
    assert retry_delay_ms(2, 2.0) == 4000
    assert retry_delay_ms(3, 2.0) == 8000


def test_retry_queue_names() -> None:
    assert retry_queue_name(1, 2.0) == "payments.new.retry.2000ms"
    assert retry_queue_name(2, 2.0) == "payments.new.retry.4000ms"


@pytest.mark.parametrize("attempt", [1, 2, 3])
def test_retry_delay_grows(attempt: int) -> None:
    if attempt > 1:
        assert retry_delay_ms(attempt, 2.0) > retry_delay_ms(attempt - 1, 2.0)
