"""End-to-end journeys exercised purely through the HTTP API.

Only the admin account and its header are seeded directly (there is no
admin-creation endpoint); every other step is a real API call.
"""

from httpx import AsyncClient

from tests.helpers import DEFAULT_PASSWORD, future_slot

REGISTER_URL = "/api/v1/auth/register"
LOGIN_URL = "/api/v1/auth/login"
SERVICES_URL = "/api/v1/services/"
BOOKINGS_URL = "/api/v1/bookings/"


async def register_and_login(
    client: AsyncClient,
    *,
    email: str,
    full_name: str = "Journey User",
) -> dict[str, str]:
    registration = await client.post(
        REGISTER_URL,
        json={"email": email, "password": DEFAULT_PASSWORD, "full_name": full_name},
    )
    assert registration.status_code == 201

    login = await client.post(
        LOGIN_URL,
        json={"email": email, "password": DEFAULT_PASSWORD},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def test_complete_booking_lifecycle(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    customer_headers = await register_and_login(client, email="journey@example.com")

    # 1. An admin publishes a bookable service.
    created_service = await client.post(
        SERVICES_URL,
        json={
            "name": "Aromatherapy Massage",
            "description": "Calming oils and light pressure",
            "price": "120.00",
            "duration_minutes": 90,
        },
        headers=admin_headers,
    )
    assert created_service.status_code == 201
    service = created_service.json()

    # 2. A customer discovers it in the public catalogue.
    catalogue = await client.get(SERVICES_URL)
    assert [item["id"] for item in catalogue.json()] == [service["id"]]

    # 3. The customer books a slot.
    slot = future_slot(minutes=240)
    created_booking = await client.post(
        BOOKINGS_URL,
        json={
            "service_id": service["id"],
            "scheduled_at": slot.isoformat(),
            "notes": "Please focus on shoulders",
        },
        headers=customer_headers,
    )
    assert created_booking.status_code == 201
    booking = created_booking.json()
    assert booking["status"] == "PENDING"
    assert booking["service_name"] == "Aromatherapy Massage"
    assert float(booking["price"]) == 120.0

    # 4. It shows up in the customer's history.
    mine = await client.get(f"{BOOKINGS_URL}me", headers=customer_headers)
    assert [item["id"] for item in mine.json()] == [booking["id"]]

    # 5. The admin walks it through the operational workflow.
    for status in ("CONFIRMED", "IN_PROGRESS", "COMPLETED"):
        transition = await client.patch(
            f"{BOOKINGS_URL}{booking['id']}/status",
            json={"status": status},
            headers=admin_headers,
        )
        assert transition.status_code == 200
        assert transition.json()["status"] == status

    # 6. A completed booking can no longer be cancelled by the customer.
    late_cancel = await client.post(
        f"{BOOKINGS_URL}{booking['id']}/cancel",
        headers=customer_headers,
    )
    assert late_cancel.status_code == 409
    assert late_cancel.json()["error"]["code"] == "invalid_status_transition"

    # 7. The admin sees the final state.
    all_bookings = await client.get(BOOKINGS_URL, headers=admin_headers)
    assert all_bookings.json()[0]["status"] == "COMPLETED"


async def test_cancel_and_rebook_journey(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    customer_headers = await register_and_login(client, email="rebook@example.com")
    service = (
        await client.post(
            SERVICES_URL,
            json={"name": "Sports Massage", "price": "80.00", "duration_minutes": 60},
            headers=admin_headers,
        )
    ).json()
    slot = future_slot(minutes=180)

    first = await client.post(
        BOOKINGS_URL,
        json={"service_id": service["id"], "scheduled_at": slot.isoformat()},
        headers=customer_headers,
    )
    cancelled = await client.post(
        f"{BOOKINGS_URL}{first.json()['id']}/cancel",
        headers=customer_headers,
    )
    second = await client.post(
        BOOKINGS_URL,
        json={"service_id": service["id"], "scheduled_at": slot.isoformat()},
        headers=customer_headers,
    )

    assert first.status_code == 201
    assert cancelled.json()["status"] == "CANCELLED"
    assert second.status_code == 201

    history = await client.get(f"{BOOKINGS_URL}me", headers=customer_headers)
    statuses = sorted(item["status"] for item in history.json())
    assert statuses == ["CANCELLED", "PENDING"]


async def test_two_customers_compete_for_one_slot(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    first_headers = await register_and_login(client, email="first@example.com")
    second_headers = await register_and_login(client, email="second@example.com")
    service = (
        await client.post(
            SERVICES_URL,
            json={"name": "Hot Stone Therapy", "price": "150.00", "duration_minutes": 90},
            headers=admin_headers,
        )
    ).json()
    slot = future_slot(minutes=300)

    first = await client.post(
        BOOKINGS_URL,
        json={"service_id": service["id"], "scheduled_at": slot.isoformat()},
        headers=first_headers,
    )
    second = await client.post(
        BOOKINGS_URL,
        json={"service_id": service["id"], "scheduled_at": slot.isoformat()},
        headers=second_headers,
    )

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "booking_conflict"


async def test_customer_cannot_reach_admin_workflow(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    customer_headers = await register_and_login(client, email="nosy@example.com")
    service = (
        await client.post(
            SERVICES_URL,
            json={"name": "Private Service", "price": "50.00", "duration_minutes": 30},
            headers=admin_headers,
        )
    ).json()
    booking = (
        await client.post(
            BOOKINGS_URL,
            json={
                "service_id": service["id"],
                "scheduled_at": future_slot(minutes=120).isoformat(),
            },
            headers=customer_headers,
        )
    ).json()

    listing = await client.get(BOOKINGS_URL, headers=customer_headers)
    transition = await client.patch(
        f"{BOOKINGS_URL}{booking['id']}/status",
        json={"status": "CONFIRMED"},
        headers=customer_headers,
    )
    delete_service = await client.delete(f"{SERVICES_URL}{service['id']}", headers=customer_headers)

    assert listing.status_code == 403
    assert transition.status_code == 403
    assert delete_service.status_code == 403


async def test_new_customer_sees_only_their_own_history(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    returning_headers = await register_and_login(client, email="returning@example.com")
    newcomer_headers = await register_and_login(client, email="newcomer@example.com")
    service = (
        await client.post(
            SERVICES_URL,
            json={"name": "Express Facial", "price": "40.00", "duration_minutes": 30},
            headers=admin_headers,
        )
    ).json()
    await client.post(
        BOOKINGS_URL,
        json={"service_id": service["id"], "scheduled_at": future_slot(minutes=400).isoformat()},
        headers=returning_headers,
    )

    newcomer_history = await client.get(f"{BOOKINGS_URL}me", headers=newcomer_headers)

    assert newcomer_history.status_code == 200
    assert newcomer_history.json() == []
