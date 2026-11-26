from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.routes import api_router, health_router
from app.db.session import engine
from app.domain.exceptions import IdempotencyKeyConflictError, PaymentNotFoundError


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="Payments Service", lifespan=lifespan)
    app.include_router(api_router)
    app.include_router(health_router)

    @app.exception_handler(PaymentNotFoundError)
    async def payment_not_found_handler(
        request: Request, exc: PaymentNotFoundError
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": "Payment not found"})

    @app.exception_handler(IdempotencyKeyConflictError)
    async def idempotency_conflict_handler(
        request: Request, exc: IdempotencyKeyConflictError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={"detail": "Idempotency key already used with a different request body"},
        )

    return app


app = create_app()
