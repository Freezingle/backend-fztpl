"""Shared fixtures for the backend test suite.

Isolation model
---------------
Every test gets its own on-disk SQLite database (a ``tmp_path`` file) created
from the SQLAlchemy metadata. A file database is used instead of ``:memory:``
because each request opens its own session/connection; with an in-memory
database the schema would not be shared between them.

PostgreSQL fixtures exist for behaviour SQLite cannot emulate: row-level
locking (``SELECT ... FOR UPDATE``) and therefore real transactional
concurrency. They are skipped unless ``TEST_POSTGRES_URL`` is set, e.g.::

    TEST_POSTGRES_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/testdb
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

import app.models  # noqa: F401  # register every table on Base.metadata
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db_session
from app.main import create_app
from app.models.service import Service
from app.models.user import User, UserRole
from tests.helpers import (
    DEFAULT_PASSWORD,
    bearer_headers,
    create_booking,
    create_service,
    create_user,
)

TEST_JWT_SECRET = "test-jwt-secret-key-0123456789abcdef"
TEST_POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL")

MakeUser = Callable[..., Awaitable[User]]
MakeService = Callable[..., Awaitable[Service]]
MakeBooking = Callable[..., Awaitable[Any]]


def _apply_test_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        "APP_NAME": "service-booking-and-order-management-system",
        "APP_ENV": "testing",
        "DEBUG": "false",
        "JWT_SECRET_KEY": TEST_JWT_SECRET,
        "JWT_ALGORITHM": "HS256",
        "ACCESS_TOKEN_EXPIRE_MINUTES": "30",
        "REFRESH_TOKEN_EXPIRE_DAYS": "7",
        "BACKEND_CORS_ORIGINS": "http://testserver,http://localhost:3000",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Give every test the same deterministic settings and a clean cache."""
    _apply_test_environment(monkeypatch)
    yield
    get_settings.cache_clear()


@pytest.fixture
def settings(isolated_settings: None) -> Settings:
    # Resolved from the environment configured by ``isolated_settings`` so the
    # application and the token helpers share the same signing secret.
    return get_settings()


@pytest.fixture
async def db_engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        poolclass=NullPool,
        connect_args={"timeout": 30},
    )

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    yield engine
    await engine.dispose()


@pytest.fixture
def session_factory(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


@pytest.fixture
async def db_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session


@pytest.fixture
async def app(
    settings: Settings, session_factory: async_sessionmaker[AsyncSession]
) -> AsyncIterator[Any]:
    application = create_app(settings)

    async def override_db_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    application.dependency_overrides[get_db_session] = override_db_session
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
async def client(app: Any) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as async_client:
        yield async_client


@pytest.fixture
def make_user(db_session: AsyncSession) -> MakeUser:
    async def _make_user(**overrides: Any) -> User:
        return await create_user(db_session, **overrides)

    return _make_user


@pytest.fixture
def make_service(db_session: AsyncSession) -> MakeService:
    async def _make_service(**overrides: Any) -> Service:
        return await create_service(db_session, **overrides)

    return _make_service


@pytest.fixture
def make_booking(db_session: AsyncSession) -> MakeBooking:
    async def _make_booking(**overrides: Any) -> Any:
        return await create_booking(db_session, **overrides)

    return _make_booking


@pytest.fixture
async def customer(make_user: MakeUser) -> User:
    return await make_user(email="customer@example.com", full_name="Customer")


@pytest.fixture
async def other_customer(make_user: MakeUser) -> User:
    return await make_user(email="other@example.com", full_name="Other Customer")


@pytest.fixture
async def admin(make_user: MakeUser) -> User:
    return await make_user(
        email="admin@example.com",
        full_name="Admin",
        role=UserRole.ADMIN,
    )


@pytest.fixture
async def service(make_service: MakeService) -> Service:
    return await make_service()


@pytest.fixture
def auth_headers(customer: User) -> dict[str, str]:
    return bearer_headers(customer)


@pytest.fixture
def other_customer_headers(other_customer: User) -> dict[str, str]:
    return bearer_headers(other_customer)


@pytest.fixture
def admin_headers(admin: User) -> dict[str, str]:
    return bearer_headers(admin)


@pytest.fixture
def customer_credentials(customer: User) -> dict[str, str]:
    return {"email": customer.email, "password": DEFAULT_PASSWORD}


# ---------------------------------------------------------------------------
# PostgreSQL fixtures (row locking / transactional concurrency)
# ---------------------------------------------------------------------------


@pytest.fixture
async def postgres_engine() -> AsyncIterator[AsyncEngine]:
    if not TEST_POSTGRES_URL:
        pytest.skip("TEST_POSTGRES_URL is not set; PostgreSQL-backed concurrency tests are skipped")

    engine = create_async_engine(TEST_POSTGRES_URL, poolclass=NullPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)

    yield engine

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
def postgres_session_factory(
    postgres_engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=postgres_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


@pytest.fixture
async def postgres_db_session(
    postgres_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with postgres_session_factory() as session:
        yield session


@pytest.fixture
async def postgres_client(
    settings: Settings,
    postgres_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    application = create_app(settings)

    async def override_db_session() -> AsyncIterator[AsyncSession]:
        async with postgres_session_factory() as session:
            yield session

    application.dependency_overrides[get_db_session] = override_db_session

    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://testserver",
    ) as async_client:
        yield async_client

    application.dependency_overrides.clear()
