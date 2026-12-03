"""Concurrency tests against PostgreSQL.

These tests need real row-level locking: SQLite silently ignores
``SELECT ... FOR UPDATE`` and serialises writers, so it cannot demonstrate that
the anti-double-booking logic is safe. Point ``TEST_POSTGRES_URL`` at a
throwaway database to run them.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import AppError, DuplicateResourceError
from app.models.booking import Booking, BookingStatus
from app.models.user import User
from app.repositories.booking_repository import BookingRepository
from app.services.booking_service import BookingService
from tests.helpers import (
    DEFAULT_PASSWORD,
    bearer_headers,
    create_service,
    create_user,
    future_slot,
)

pytestmark = pytest.mark.postgres


async def attempt_booking(
    session_factory,
    customer_id,
    service_id,
    slot: datetime,
) -> tuple[str, Any]:
    async with session_factory() as session:
        service = BookingService(BookingRepository(session))
        try:
            booking = await service.create_booking(customer_id, service_id, slot)
            await session.commit()
        except AppError as exc:
            await session.rollback()
            return ("app_error", exc.code)
        except Exception as exc:  # noqa: BLE001 - surfaced in the assertion below
            await session.rollback()
            return ("exception", type(exc).__name__)
        return ("created", booking.id)


async def test_concurrent_bookings_for_one_slot_create_exactly_one(
    postgres_session_factory, postgres_db_session
) -> None:
    customer = await create_user(postgres_db_session, email="race@example.com")
    service = await create_service(postgres_db_session, duration_minutes=60)
    slot = future_slot(minutes=120)

    outcomes = await asyncio.gather(
        *(
            attempt_booking(
                postgres_session_factory,
                customer.id,
                service.id,
                slot,
            )
            for _ in range(10)
        )
    )

    created = [outcome for outcome in outcomes if outcome[0] == "created"]
    rejected = [outcome for outcome in outcomes if outcome[0] != "created"]

    assert len(created) == 1, outcomes
    # Creating the booking also takes the service, so every loser sees an
    # inactive (and therefore missing) service rather than a slot conflict.
    assert rejected == [("app_error", "not_found")] * 9, outcomes

    total = await postgres_db_session.scalar(
        select(func.count()).select_from(Booking).where(Booking.service_id == service.id)
    )
    assert total == 1


async def test_concurrent_bookings_for_different_slots_still_take_the_service_once(
    postgres_session_factory, postgres_db_session
) -> None:
    customer = await create_user(postgres_db_session, email="adjacent@example.com")
    service = await create_service(postgres_db_session, duration_minutes=30)
    first_slot = future_slot(minutes=200)

    outcomes = await asyncio.gather(
        *(
            attempt_booking(
                postgres_session_factory,
                customer.id,
                service.id,
                first_slot + timedelta(minutes=30 * index),
            )
            for index in range(4)
        )
    )

    assert [outcome[0] for outcome in outcomes].count("created") == 1, outcomes


async def test_concurrent_cancellation_of_one_booking_happens_once(
    postgres_session_factory, postgres_db_session
) -> None:
    customer = await create_user(postgres_db_session, email="cancel-race@example.com")
    service = await create_service(postgres_db_session, duration_minutes=60)
    slot = future_slot(minutes=150)

    async with postgres_session_factory() as session:
        booking = await BookingService(BookingRepository(session)).create_booking(
            customer.id, service.id, slot
        )
        await session.commit()
        booking_id = booking.id

    async def attempt_cancel() -> tuple[str, Any]:
        async with postgres_session_factory() as session:
            service_layer = BookingService(BookingRepository(session))
            try:
                cancelled = await service_layer.cancel_booking(booking_id, customer.id)
                await session.commit()
            except AppError as exc:
                await session.rollback()
                return ("app_error", exc.code)
            return ("cancelled", cancelled.status)

    outcomes = await asyncio.gather(*(attempt_cancel() for _ in range(6)))

    assert [outcome for outcome in outcomes if outcome[0] == "cancelled"] == [
        ("cancelled", BookingStatus.CANCELLED)
    ]
    assert [outcome for outcome in outcomes if outcome[0] == "app_error"] == [
        ("app_error", "invalid_status_transition")
    ] * 5


async def test_concurrent_registration_keeps_a_single_user(
    postgres_session_factory, postgres_db_session
) -> None:
    from app.repositories.refresh_token_repository import RefreshTokenRepository
    from app.repositories.user_repository import UserRepository
    from app.schemas.user import UserCreate
    from app.services.auth_service import AuthService

    async def attempt_registration() -> str:
        async with postgres_session_factory() as session:
            auth = AuthService(
                UserRepository(session),
                RefreshTokenRepository(session),
            )
            try:
                await auth.register_user(
                    UserCreate(
                        email="simultaneous@example.com",
                        password=DEFAULT_PASSWORD,
                        full_name="Simultaneous",
                    )
                )
                await session.commit()
            except DuplicateResourceError:
                await session.rollback()
                return "duplicate"
            except IntegrityError:
                await session.rollback()
                return "integrity_error"
            return "created"

    outcomes = await asyncio.gather(*(attempt_registration() for _ in range(5)))

    assert outcomes.count("created") == 1, outcomes

    total = await postgres_db_session.scalar(
        select(func.count()).select_from(User).where(User.email == "simultaneous@example.com")
    )
    assert total == 1


async def test_api_prevents_double_booking_under_load(postgres_client, postgres_db_session) -> None:
    customer = await create_user(postgres_db_session, email="api-race@example.com")
    service = await create_service(postgres_db_session, duration_minutes=60)
    slot = future_slot(minutes=300)
    headers = bearer_headers(customer)

    async def book() -> int:
        response = await postgres_client.post(
            "/api/v1/bookings/",
            json={"service_id": str(service.id), "scheduled_at": slot.isoformat()},
            headers=headers,
        )
        return response.status_code

    statuses = await asyncio.gather(*(book() for _ in range(8)))

    assert statuses.count(201) == 1, statuses
    assert statuses.count(404) == 7, statuses

    total = await postgres_db_session.scalar(
        select(func.count()).select_from(Booking).where(Booking.service_id == service.id)
    )
    assert total == 1
