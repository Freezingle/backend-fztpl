"""Integration tests for the user detail endpoint."""

from httpx import AsyncClient


async def test_user_can_read_their_own_profile(
    client: AsyncClient, auth_headers: dict[str, str], customer
) -> None:
    response = await client.get(f"/api/v1/users/{customer.id}", headers=auth_headers)

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == str(customer.id)
    assert payload["email"] == customer.email
    assert "hashed_password" not in payload


async def test_user_cannot_read_another_profile(
    client: AsyncClient, auth_headers: dict[str, str], other_customer
) -> None:
    response = await client.get(f"/api/v1/users/{other_customer.id}", headers=auth_headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_user_id_must_be_a_uuid(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    response = await client.get("/api/v1/users/not-a-uuid", headers=auth_headers)

    assert response.status_code == 422


async def test_user_endpoint_requires_authentication(client: AsyncClient, customer) -> None:
    response = await client.get(f"/api/v1/users/{customer.id}")

    assert response.status_code == 401
