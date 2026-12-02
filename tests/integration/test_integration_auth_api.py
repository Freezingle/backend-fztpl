"""Integration tests for registration, login and the current-user endpoint."""

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import verify_password
from app.models.user import User
from tests.helpers import DEFAULT_PASSWORD

REGISTER_URL = "/api/v1/auth/register"
LOGIN_URL = "/api/v1/auth/login"
ME_URL = "/api/v1/auth/me"


async def register(
    client: AsyncClient,
    *,
    email: str = "new-user@example.com",
    password: str = DEFAULT_PASSWORD,
    full_name: str | None = "New User",
):
    return await client.post(
        REGISTER_URL,
        json={"email": email, "password": password, "full_name": full_name},
    )


async def test_register_returns_created_user_without_secrets(client: AsyncClient) -> None:
    response = await register(client)

    assert response.status_code == 201
    payload = response.json()
    assert payload["email"] == "new-user@example.com"
    assert payload["full_name"] == "New User"
    assert payload["role"] == "CUSTOMER"
    assert payload["is_active"] is True
    assert payload["is_superuser"] is False
    assert "password" not in payload
    assert "hashed_password" not in payload
    assert response.headers["location"].endswith(payload["id"])


async def test_register_persists_hashed_password(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await register(client)

    result = await db_session.execute(select(User).where(User.email == "new-user@example.com"))
    user = result.scalar_one()

    assert user.hashed_password != DEFAULT_PASSWORD
    assert verify_password(DEFAULT_PASSWORD, user.hashed_password)


async def test_register_normalises_email_to_lowercase(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    response = await register(client, email="Mixed.Case@Example.COM")

    assert response.status_code == 201
    assert response.json()["email"] == "mixed.case@example.com"


async def test_register_rejects_duplicate_email(client: AsyncClient) -> None:
    await register(client)

    response = await register(client)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "duplicate_resource"


async def test_register_rejects_duplicate_email_in_different_case(client: AsyncClient) -> None:
    await register(client, email="user@example.com")

    response = await register(client, email="USER@Example.com")

    assert response.status_code == 409


async def test_register_validation_errors_are_structured(client: AsyncClient) -> None:
    response = await client.post(
        REGISTER_URL,
        json={"email": "not-an-email", "password": "short"},
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert len(error["details"]) >= 2


async def test_login_returns_bearer_token(
    client: AsyncClient, customer_credentials: dict[str, str]
) -> None:
    response = await client.post(LOGIN_URL, json=customer_credentials)

    assert response.status_code == 200
    payload = response.json()
    assert payload["token_type"] == "bearer"
    assert payload["access_token"]


async def test_login_is_case_insensitive_for_email(
    client: AsyncClient, customer_credentials: dict[str, str]
) -> None:
    credentials = {**customer_credentials, "email": "CUSTOMER@Example.com"}

    response = await client.post(LOGIN_URL, json=credentials)

    assert response.status_code == 200


async def test_login_rejects_wrong_password(
    client: AsyncClient, customer_credentials: dict[str, str]
) -> None:
    credentials = {**customer_credentials, "password": "Definitely-Wrong-1"}

    response = await client.post(LOGIN_URL, json=credentials)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_login_rejects_unknown_email(client: AsyncClient) -> None:
    response = await client.post(
        LOGIN_URL,
        json={"email": "ghost@example.com", "password": DEFAULT_PASSWORD},
    )

    assert response.status_code == 401


async def test_login_rejects_inactive_account(client: AsyncClient, make_user) -> None:
    await make_user(email="inactive@example.com", is_active=False)

    response = await client.post(
        LOGIN_URL,
        json={"email": "inactive@example.com", "password": DEFAULT_PASSWORD},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "inactive_user"


async def test_me_returns_the_authenticated_user(
    client: AsyncClient, auth_headers: dict[str, str], customer
) -> None:
    response = await client.get(ME_URL, headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["id"] == str(customer.id)
    assert response.json()["email"] == customer.email


async def test_me_requires_a_token(client: AsyncClient) -> None:
    response = await client.get(ME_URL)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_me_rejects_a_token_for_a_deleted_user(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession, customer
) -> None:
    await db_session.delete(customer)
    await db_session.commit()

    response = await client.get(ME_URL, headers=auth_headers)

    assert response.status_code == 401
