"""Security tests for authorization: roles, ownership and privilege escalation."""

from datetime import UTC, datetime, timedelta

import jwt
from httpx import AsyncClient

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.user import User, UserRole

SERVICES_URL = "/api/v1/services/"
BOOKINGS_URL = "/api/v1/bookings/"


async def test_customer_cannot_create_a_service(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.post(
        SERVICES_URL,
        json={"name": "Sneaky Service", "price": "1.00", "duration_minutes": 30},
        headers=auth_headers,
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


async def test_customer_cannot_update_a_service(
    client: AsyncClient, auth_headers: dict[str, str], service
) -> None:
    response = await client.patch(
        f"{SERVICES_URL}{service.id}",
        json={"price": "0.01"},
        headers=auth_headers,
    )

    assert response.status_code == 403


async def test_customer_cannot_delete_a_service(
    client: AsyncClient, auth_headers: dict[str, str], service
) -> None:
    response = await client.delete(f"{SERVICES_URL}{service.id}", headers=auth_headers)

    assert response.status_code == 403
    assert (await client.get(f"{SERVICES_URL}{service.id}")).status_code == 200


async def test_customer_cannot_list_every_booking(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.get(BOOKINGS_URL, headers=auth_headers)

    assert response.status_code == 403


async def test_customer_cannot_change_a_booking_status(
    client: AsyncClient, auth_headers: dict[str, str], service, make_booking, customer
) -> None:
    booking = await make_booking(customer=customer, service=service)

    response = await client.patch(
        f"{BOOKINGS_URL}{booking.id}/status",
        json={"status": "CONFIRMED"},
        headers=auth_headers,
    )

    assert response.status_code == 403


async def test_customer_cannot_cancel_someone_elses_booking(
    client: AsyncClient, auth_headers: dict[str, str], service, make_booking, other_customer
) -> None:
    victim_booking = await make_booking(customer=other_customer, service=service)

    response = await client.post(
        f"{BOOKINGS_URL}{victim_booking.id}/cancel",
        headers=auth_headers,
    )

    assert response.status_code == 404
    assert (await client.get(f"{BOOKINGS_URL}me", headers=auth_headers)).json() == []


async def test_admin_cancel_endpoint_is_still_owner_scoped(
    client: AsyncClient, admin_headers: dict[str, str], service, make_booking, customer
) -> None:
    booking = await make_booking(customer=customer, service=service)

    response = await client.post(f"{BOOKINGS_URL}{booking.id}/cancel", headers=admin_headers)

    assert response.status_code == 404


async def test_customer_cannot_read_another_users_profile(
    client: AsyncClient, auth_headers: dict[str, str], other_customer
) -> None:
    response = await client.get(f"/api/v1/users/{other_customer.id}", headers=auth_headers)

    assert response.status_code == 404


async def test_role_claim_in_token_does_not_grant_admin(
    client: AsyncClient, customer: User
) -> None:
    settings = get_settings()
    forged = jwt.encode(
        {
            "sub": str(customer.id),
            "role": "ADMIN",
            "is_superuser": True,
            "type": "access",
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )

    response = await client.post(
        SERVICES_URL,
        json={"name": "Forged Service", "price": "1.00", "duration_minutes": 30},
        headers={"Authorization": f"Bearer {forged}"},
    )

    assert response.status_code == 403


async def test_customer_cannot_assign_a_booking_to_another_customer(
    client: AsyncClient,
    auth_headers: dict[str, str],
    service,
    other_customer: User,
) -> None:
    from tests.helpers import future_slot

    response = await client.post(
        BOOKINGS_URL,
        json={
            "service_id": str(service.id),
            "scheduled_at": future_slot(minutes=120).isoformat(),
            "customer_id": str(other_customer.id),
        },
        headers=auth_headers,
    )

    assert response.status_code == 201
    assert response.json()["customer_id"] != str(other_customer.id)


async def test_admin_can_use_admin_endpoints(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    created = await client.post(
        SERVICES_URL,
        json={"name": "Admin Service", "price": "10.00", "duration_minutes": 30},
        headers=admin_headers,
    )
    listing = await client.get(BOOKINGS_URL, headers=admin_headers)

    assert created.status_code == 201
    assert listing.status_code == 200


async def test_inactive_admin_token_cannot_administer(client: AsyncClient, make_user) -> None:
    inactive_admin = await make_user(
        email="inactive-admin@example.com",
        role=UserRole.ADMIN,
        is_active=False,
    )
    token = create_access_token(inactive_admin.id)

    response = await client.post(
        SERVICES_URL,
        json={"name": "Blocked Service", "price": "10.00", "duration_minutes": 30},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "inactive_user"
