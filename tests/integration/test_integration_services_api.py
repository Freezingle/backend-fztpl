"""Integration tests for the services API."""

from decimal import Decimal

from httpx import AsyncClient

SERVICES_URL = "/api/v1/services/"


def service_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": "Deep Tissue Massage",
        "description": "Firm pressure, sixty minutes",
        "price": "75.00",
        "duration_minutes": 60,
    }
    payload.update(overrides)
    return payload


async def test_admin_can_create_a_service(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    response = await client.post(SERVICES_URL, json=service_payload(), headers=admin_headers)

    assert response.status_code == 201
    payload = response.json()
    assert payload["name"] == "Deep Tissue Massage"
    assert Decimal(str(payload["price"])) == Decimal("75.00")
    assert payload["duration_minutes"] == 60
    assert payload["is_active"] is True


async def test_create_service_rejects_duplicate_name(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    await client.post(SERVICES_URL, json=service_payload(), headers=admin_headers)

    response = await client.post(
        SERVICES_URL,
        json=service_payload(name="deep tissue massage"),
        headers=admin_headers,
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "duplicate_resource"


async def test_create_service_validates_fields(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    response = await client.post(
        SERVICES_URL,
        json=service_payload(price="-1", duration_minutes=0, name="x"),
        headers=admin_headers,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_listing_services_is_public(client: AsyncClient, service) -> None:
    response = await client.get(SERVICES_URL)

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [str(service.id)]


async def test_listing_hides_inactive_services(client: AsyncClient, make_service) -> None:
    await make_service(name="Active Service")
    await make_service(name="Hidden Service", is_active=False)

    response = await client.get(SERVICES_URL)

    assert response.status_code == 200
    names = [item["name"] for item in response.json()]
    assert names == ["Active Service"]


async def test_listing_supports_search_and_pagination(client: AsyncClient, make_service) -> None:
    await make_service(name="Deep Tissue Massage")
    await make_service(name="Swedish Massage")
    await make_service(name="Hot Stone Therapy")

    filtered = await client.get(SERVICES_URL, params={"search": "massage"})
    paginated = await client.get(SERVICES_URL, params={"limit": 1})

    assert {item["name"] for item in filtered.json()} == {
        "Deep Tissue Massage",
        "Swedish Massage",
    }
    assert len(paginated.json()) == 1


async def test_pagination_rejects_out_of_range_limit(client: AsyncClient) -> None:
    response = await client.get(SERVICES_URL, params={"limit": 101})

    assert response.status_code == 422


async def test_get_service_by_id(client: AsyncClient, service) -> None:
    response = await client.get(f"{SERVICES_URL}{service.id}")

    assert response.status_code == 200
    assert response.json()["id"] == str(service.id)


async def test_get_unknown_service_returns_404(client: AsyncClient) -> None:
    response = await client.get(f"{SERVICES_URL}00000000-0000-0000-0000-000000000000")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_get_inactive_service_returns_404(client: AsyncClient, make_service) -> None:
    hidden = await make_service(is_active=False)

    response = await client.get(f"{SERVICES_URL}{hidden.id}")

    assert response.status_code == 404


async def test_admin_can_update_a_service(
    client: AsyncClient, admin_headers: dict[str, str], service
) -> None:
    response = await client.patch(
        f"{SERVICES_URL}{service.id}",
        json={"price": "99.99", "duration_minutes": 90},
        headers=admin_headers,
    )

    assert response.status_code == 200
    payload = response.json()
    assert Decimal(str(payload["price"])) == Decimal("99.99")
    assert payload["duration_minutes"] == 90
    assert payload["name"] == service.name


async def test_admin_can_deactivate_a_service(
    client: AsyncClient, admin_headers: dict[str, str], service
) -> None:
    await client.patch(
        f"{SERVICES_URL}{service.id}",
        json={"is_active": False},
        headers=admin_headers,
    )

    public_response = await client.get(f"{SERVICES_URL}{service.id}")
    listing = await client.get(SERVICES_URL)

    assert public_response.status_code == 404
    assert listing.json() == []


async def test_admin_can_delete_a_service(
    client: AsyncClient, admin_headers: dict[str, str], service
) -> None:
    response = await client.delete(f"{SERVICES_URL}{service.id}", headers=admin_headers)

    assert response.status_code == 204
    assert (await client.get(f"{SERVICES_URL}{service.id}")).status_code == 404


async def test_update_unknown_service_returns_404(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    response = await client.patch(
        f"{SERVICES_URL}00000000-0000-0000-0000-000000000000",
        json={"price": "10.00"},
        headers=admin_headers,
    )

    assert response.status_code == 404


async def test_delete_unknown_service_returns_404(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    response = await client.delete(
        f"{SERVICES_URL}00000000-0000-0000-0000-000000000000",
        headers=admin_headers,
    )

    assert response.status_code == 404
