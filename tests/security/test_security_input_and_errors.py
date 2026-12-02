"""Security tests for input handling, CORS policy and error response hygiene."""

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session

SERVICES_URL = "/api/v1/services/"


async def test_search_input_cannot_break_the_query(client: AsyncClient, service) -> None:
    response = await client.get(
        SERVICES_URL,
        params={"search": "'; DROP TABLE services; --"},
    )

    assert response.status_code == 200
    assert response.json() == []
    # The table is still there and readable.
    assert (await client.get(SERVICES_URL)).json() != []


async def test_search_input_handles_sql_wildcards(client: AsyncClient, service) -> None:
    response = await client.get(SERVICES_URL, params={"search": "%_%"})

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [str(service.id)]


async def test_uuid_path_parameters_are_validated(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    attempts = [
        await client.get("/api/v1/users/1%20OR%201=1", headers=auth_headers),
        await client.get("/api/v1/services/not-a-uuid"),
        await client.post("/api/v1/bookings/not-a-uuid/cancel", headers=auth_headers),
    ]

    assert [response.status_code for response in attempts] == [422, 422, 422]


async def test_oversized_booking_notes_are_rejected(
    client: AsyncClient, auth_headers: dict[str, str], service
) -> None:
    from tests.helpers import future_slot

    response = await client.post(
        "/api/v1/bookings/",
        json={
            "service_id": str(service.id),
            "scheduled_at": future_slot(minutes=120).isoformat(),
            "notes": "x" * 2001,
        },
        headers=auth_headers,
    )

    assert response.status_code == 422


async def test_error_responses_do_not_leak_internal_details(client: AsyncClient, customer) -> None:
    response = await client.get("/api/v1/services/00000000-0000-0000-0000-000000000000")

    body = response.text.lower()
    assert response.status_code == 404
    for leaked in ("traceback", "sqlalchemy", "select ", ".py", "postgres"):
        assert leaked not in body


async def test_database_failures_are_masked(client: AsyncClient, app) -> None:
    async def broken_session() -> AsyncIterator[AsyncSession]:
        raise OperationalError(
            "SELECT secret_column FROM users WHERE token = 'super-secret-value'",
            {},
            Exception("connection refused by 10.0.0.1"),
        )
        yield  # pragma: no cover

    app.dependency_overrides[get_db_session] = broken_session

    response = await client.get("/api/v1/ready")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"
    body = response.text.lower()
    for leaked in ("select secret_column", "super-secret-value", "10.0.0.1", "traceback"):
        assert leaked not in body


async def test_unexpected_errors_are_masked(app) -> None:
    async def exploding_session() -> AsyncIterator[AsyncSession]:
        raise RuntimeError("internal detail that must not reach the client")
        yield  # pragma: no cover

    app.dependency_overrides[get_db_session] = exploding_session

    # Starlette re-raises unhandled errors after producing the 500 response, so
    # the transport must not propagate them to the test client.
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://testserver",
    ) as masked_client:
        response = await masked_client.get("/api/v1/ready")

    assert response.status_code == 500
    assert response.json()["error"] == {
        "code": "internal_server_error",
        "message": "Internal server error",
    }
    assert "internal detail" not in response.text


async def test_cors_allows_configured_origin(client: AsyncClient) -> None:
    response = await client.get(
        "/api/v1/health",
        headers={"Origin": "http://localhost:3000"},
    )

    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


async def test_cors_rejects_untrusted_origin(client: AsyncClient) -> None:
    response = await client.get(
        "/api/v1/health",
        headers={"Origin": "https://evil.example.com"},
    )

    assert "access-control-allow-origin" not in response.headers


async def test_cors_preflight_from_untrusted_origin_is_refused(client: AsyncClient) -> None:
    response = await client.options(
        "/api/v1/services/",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


async def test_password_strength_minimum_is_enforced(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "weak@example.com", "password": "short"},
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {"service_id": "00000000-0000-0000-0000-000000000000", "scheduled_at": "nope"},
        {"scheduled_at": "2099-01-01T00:00:00+00:00"},
        {"service_id": "00000000-0000-0000-0000-000000000000"},
    ],
)
async def test_booking_payload_validation(
    client: AsyncClient, auth_headers: dict[str, str], payload: dict[str, object]
) -> None:
    response = await client.post("/api/v1/bookings/", json=payload, headers=auth_headers)

    assert response.status_code == 422
