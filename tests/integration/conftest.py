from collections.abc import AsyncIterator, Generator
from typing import Any, Self

import pydantic_settings
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from testcontainers.community.postgres import PostgresContainer

from app.db.models import Base


class TestSettings(pydantic_settings.BaseSettings):
    model_config = pydantic_settings.SettingsConfigDict(env_prefix="TEST_", extra="ignore")

    dev_unittest_db_dsn: str | None = None
    postgres_image: str = (
        "artifactory.raiffeisen.ru/ext-rbru-techimage-docker/postgres:11.10-alpine"
    )


class TestSessionFactory:
    maker: async_sessionmaker[AsyncSession] | None = None

    def bind(self: Self, maker: async_sessionmaker[AsyncSession]) -> None:
        self.maker = maker

    def __call__(self: Self) -> AsyncSession:
        if self.maker is None:
            raise RuntimeError("TestSession is not bound, postgres fixture did not run")
        return self.maker()


TestSession = TestSessionFactory()


class LocalPostgres:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    def get_connection_url(self) -> str:
        return self.dsn

    def __enter__(self) -> None:
        pass

    def __exit__(self, *args: Any) -> None:
        pass


@pytest.fixture(name="postgres", scope="session", autouse=True)
def fixture_postgres() -> Generator[PostgresContainer | LocalPostgres]:
    test_settings = TestSettings()
    if test_settings.dev_unittest_db_dsn:
        postgres: PostgresContainer | LocalPostgres = LocalPostgres(
            test_settings.dev_unittest_db_dsn
        )
    else:
        postgres = PostgresContainer(test_settings.postgres_image, driver="asyncpg")
    with postgres:
        yield postgres


@pytest.fixture(name="db_engine", scope="session", autouse=True)
async def fixture_db_engine(
    postgres: PostgresContainer | LocalPostgres,
) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(postgres.get_connection_url(), pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    TestSession.bind(async_sessionmaker(engine, expire_on_commit=False))
    yield engine
    await engine.dispose()


@pytest.fixture(autouse=True)
async def clean_tables(db_engine: AsyncEngine) -> AsyncIterator[None]:
    yield
    async with db_engine.begin() as conn:
        await conn.execute(text("TRUNCATE payments, outbox CASCADE"))


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    async with TestSession() as s:
        yield s
        await s.rollback()
