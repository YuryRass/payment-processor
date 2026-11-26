from app.domain.exceptions import PaymentNotFoundError

PERMANENT_ERRORS = (PaymentNotFoundError,)


def is_permanent(error: BaseException) -> bool:
    return isinstance(error, PERMANENT_ERRORS)


def is_exhausted(attempt: int, max_attempts: int) -> bool:
    return attempt >= max_attempts
