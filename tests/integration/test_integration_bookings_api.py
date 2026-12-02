"""Integration tests for the bookings API."""

from datetime import datetime, timedelta

from httpx import AsyncClient

from tests.helpers import future_slot

BOOKINGS_URL = "/api/v1/bookings/"


def booking_payload(service, scheduled_at: datetime, notes: str | None = None) -> dict[str, object]:
    return {
        "service_id": str(service.id),
        "scheduled_at": scheduled_at.isoformat(),
        "notes": notes,
    }


async def test_customer_can_create_a_booking(
    client: AsyncClient, auth_headers: dict[str, str], service
) -> None:
    slot = future_slot(minutes=120)

    response = await client.post(
        BOOKINGS_URL,
        json=booking_payload(service, slot, notes="First visit"),
        headers=auth_headers,
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["service_id"] == str(service.id)
    assert payload["service_name"] == service.name
    assert payload["status"] == "PENDING"
    assert payload["notes"] == "First visit"
    assert float(payload["price"]) == 75.0
    assert payload["duration_minutes"] == 60


async def test_booking_requires_authentication(client: AsyncClient, service) -> None:
    response = await client.post(
        BOOKINGS_URL,
        json=booking_payload(service, future_slot(minutes=120)),
    )

    assert response.status_code == 401


async def test_booking_unknown_service_returns_404(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.post(
        BOOKINGS_URL,
        json={
            "service_id": "00000000-0000-0000-0000-000000000000",
            "scheduled_at": future_slot(minutes=120).isoformat(),
        },
        headers=auth_headers,
    )

    assert response.status_code == 404


async def test_booking_inactive_service_returns_404(
    client: AsyncClient, auth_headers: dict[str, str], make_service
) -> None:
    hidden = await make_service(is_active=False)

    response = await client.post(
        BOOKINGS_URL,
        json=booking_payload(hidden, future_slot(minutes=120)),
        headers=auth_headers,
    )

    assert response.status_code == 404


async def test_booking_rejects_past_slot(
    client: AsyncClient, auth_headers: dict[str, str], service
) -> None:
    response = await client.post(
        BOOKINGS_URL,
        json=booking_payload(service, future_slot(minutes=-30)),
        headers=auth_headers,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_booking_time"


async def test_booking_requires_timezone(
    client: AsyncClient, auth_headers: dict[str, str], service
) -> None:
    response = await client.post(
        BOOKINGS_URL,
        json={
            "service_id": str(service.id),
            "scheduled_at": "2099-01-01T10:00:00",
        },
        headers=auth_headers,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_overlapping_booking_is_rejected(
    client: AsyncClient,
    auth_headers: dict[str, str],
    other_customer_headers: dict[str, str],
    service,
) -> None:
    slot = future_slot(minutes=120)
    first = await client.post(
        BOOKINGS_URL,
        json=booking_payload(service, slot),
        headers=auth_headers,
    )
    second = await client.post(
        BOOKINGS_URL,
        json=booking_payload(service, slot + timedelta(minutes=30)),
        headers=other_customer_headers,
    )

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "booking_conflict"


async def test_adjacent_booking_is_allowed(
    client: AsyncClient,
    auth_headers: dict[str, str],
    other_customer_headers: dict[str, str],
    service,
) -> None:
    slot = future_slot(minutes=120)
    await client.post(BOOKINGS_URL, json=booking_payload(service, slot), headers=auth_headers)

    response = await client.post(
        BOOKINGS_URL,
        json=booking_payload(service, slot + timedelta(minutes=60)),
        headers=other_customer_headers,
    )

    assert response.status_code == 201


async def test_cancelling_a_booking_frees_the_slot(
    client: AsyncClient,
    auth_headers: dict[str, str],
    other_customer_headers: dict[str, str],
    service,
) -> None:
    slot = future_slot(minutes=120)
    created = await client.post(
        BOOKINGS_URL, json=booking_payload(service, slot), headers=auth_headers
    )
    booking_id = created.json()["id"]

    cancelled = await client.post(f"{BOOKINGS_URL}{booking_id}/cancel", headers=auth_headers)
    rebooked = await client.post(
        BOOKINGS_URL, json=booking_payload(service, slot), headers=other_customer_headers
    )

    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert rebooked.status_code == 201


async def test_customer_can_list_only_their_bookings(
    client: AsyncClient,
    auth_headers: dict[str, str],
    other_customer_headers: dict[str, str],
    service,
    make_booking,
    customer,
    other_customer,
) -> None:
    mine = await make_booking(customer=customer, service=service)
    await make_booking(customer=other_customer, service=service)

    response = await client.get(f"{BOOKINGS_URL}me", headers=auth_headers)

    assert response.status_code == 200
    ids = [item["id"] for item in response.json()]
    assert ids == [str(mine.id)]


async def test_customer_can_filter_their_bookings_by_status(
    client: AsyncClient, auth_headers: dict[str, str], service, make_booking, customer
) -> None:
    kept = await make_booking(customer=customer, service=service, status="PENDING")
    await make_booking(customer=customer, service=service, status="CANCELLED")

    response = await client.get(
        f"{BOOKINGS_URL}me", params={"status": "PENDING"}, headers=auth_headers
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [str(kept.id)]


async def test_admin_can_list_all_bookings(
    client: AsyncClient,
    admin_headers: dict[str, str],
    service,
    make_booking,
    customer,
    other_customer,
) -> None:
    await make_booking(customer=customer, service=service)
    await make_booking(customer=other_customer, service=service)

    response = await client.get(BOOKINGS_URL, headers=admin_headers)

    assert response.status_code == 200
    assert len(response.json()) == 2


async def test_admin_can_filter_all_bookings_by_service(
    client: AsyncClient,
    admin_headers: dict[str, str],
    service,
    make_service,
    make_booking,
    customer,
) -> None:
    other_service = await make_service(name="Swedish Massage")
    await make_booking(customer=customer, service=service)
    expected = await make_booking(customer=customer, service=other_service)

    response = await client.get(
        BOOKINGS_URL, params={"service_id": str(other_service.id)}, headers=admin_headers
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [str(expected.id)]


async def test_admin_can_advance_booking_status(
    client: AsyncClient, admin_headers: dict[str, str], service, make_booking, customer
) -> None:
    booking = await make_booking(customer=customer, service=service)

    confirmed = await client.patch(
        f"{BOOKINGS_URL}{booking.id}/status",
        json={"status": "CONFIRMED"},
        headers=admin_headers,
    )
    in_progress = await client.patch(
        f"{BOOKINGS_URL}{booking.id}/status",
        json={"status": "IN_PROGRESS"},
        headers=admin_headers,
    )
    completed = await client.patch(
        f"{BOOKINGS_URL}{booking.id}/status",
        json={"status": "COMPLETED"},
        headers=admin_headers,
    )

    assert confirmed.json()["status"] == "CONFIRMED"
    assert in_progress.json()["status"] == "IN_PROGRESS"
    assert completed.json()["status"] == "COMPLETED"


async def test_admin_cannot_skip_booking_states(
    client: AsyncClient, admin_headers: dict[str, str], service, make_booking, customer
) -> None:
    booking = await make_booking(customer=customer, service=service)

    response = await client.patch(
        f"{BOOKINGS_URL}{booking.id}/status",
        json={"status": "COMPLETED"},
        headers=admin_headers,
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_status_transition"


async def test_status_update_rejects_unknown_status(
    client: AsyncClient, admin_headers: dict[str, str], service, make_booking, customer
) -> None:
    booking = await make_booking(customer=customer, service=service)

    response = await client.patch(
        f"{BOOKINGS_URL}{booking.id}/status",
        json={"status": "NOPE"},
        headers=admin_headers,
    )

    assert response.status_code == 422


async def test_cancel_unknown_booking_returns_404(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.post(
        f"{BOOKINGS_URL}00000000-0000-0000-0000-000000000000/cancel",
        headers=auth_headers,
    )

    assert response.status_code == 404


async def test_cancelling_twice_returns_conflict(
    client: AsyncClient, auth_headers: dict[str, str], service, make_booking, customer
) -> None:
    booking = await make_booking(customer=customer, service=service)

    first = await client.post(f"{BOOKINGS_URL}{booking.id}/cancel", headers=auth_headers)
    second = await client.post(f"{BOOKINGS_URL}{booking.id}/cancel", headers=auth_headers)

    assert first.status_code == 200
    assert second.status_code == 409


async def test_listing_bookings_rejects_invalid_pagination(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.get(f"{BOOKINGS_URL}me", params={"limit": 0}, headers=auth_headers)

    assert response.status_code == 422
