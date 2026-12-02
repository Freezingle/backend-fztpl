"""Integration tests for the health and readiness probes."""

from httpx import AsyncClient


async def test_health_check_reports_service_status(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "service-booking-and-order-management-system",
    }


async def test_readiness_check_verifies_the_database(client: AsyncClient) -> None:
    response = await client.get("/api/v1/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "service-booking-and-order-management-system",
        "database": "ok",
    }


async def test_health_is_not_under_auth(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/health")).status_code == 200


async def test_openapi_schema_is_available(client: AsyncClient) -> None:
    response = await client.get("/openapi.json")

    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/api/v1/bookings/" in paths
    assert "/api/v1/services/" in paths
