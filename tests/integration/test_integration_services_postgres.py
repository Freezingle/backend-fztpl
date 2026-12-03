"""PostgreSQL-only checks for service deletion.

The suite's default SQLite database does not enforce foreign keys, so the
``bookings.service_id`` RESTRICT constraint only shows up here. These tests are
skipped unless ``TEST_POSTGRES_URL`` is set (CI always sets it).
"""

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.service import Service
from app.models.user import UserRole
from tests.helpers import bearer_headers, create_booking, create_service, create_user

pytestmark = pytest.mark.postgres

SERVICES_URL = "/api/v1/services/"
BOOKINGS_URL = "/api/v1/bookings/"


async def test_delete_of_an_unbooked_service_removes_the_row(
    postgres_client: AsyncClient,
    postgres_db_session: AsyncSession,
) -> None:
    admin = await create_user(
        postgres_db_session,
        email="pg-delete-admin@example.com",
        role=UserRole.ADMIN,
    )
    service = await create_service(postgres_db_session, name="Never Booked")

    response = await postgres_client.delete(
        f"{SERVICES_URL}{service.id}",
        headers=bearer_headers(admin),
    )

    exists = await postgres_db_session.scalar(select(Service.id).where(Service.id == service.id))

    assert response.status_code == 204
    assert exists is None


async def test_delete_of_a_booked_service_keeps_an_inactive_row(
    postgres_client: AsyncClient,
    postgres_db_session: AsyncSession,
) -> None:
    admin = await create_user(
        postgres_db_session,
        email="pg-booked-admin@example.com",
        role=UserRole.ADMIN,
    )
    customer = await create_user(
        postgres_db_session,
        email="pg-booked-customer@example.com",
    )
    service = await create_service(postgres_db_session, name="Booked Service")
    await create_booking(postgres_db_session, customer=customer, service=service)

    response = await postgres_client.delete(
        f"{SERVICES_URL}{service.id}",
        headers=bearer_headers(admin),
    )

    is_active = await postgres_db_session.scalar(
        select(Service.is_active).where(Service.id == service.id)
    )
    bookings = await postgres_client.get(
        BOOKINGS_URL,
        headers=bearer_headers(admin),
    )

    assert response.status_code == 204
    assert is_active is False
    assert [item["status"] for item in bookings.json()] == ["CANCELLED"]
