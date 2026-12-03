"""Integration tests for registration, login, refresh and the current-user endpoint."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    create_refresh_token,
    hash_refresh_token,
    verify_password,
)
from app.models.refresh_token import RefreshToken
from app.models.user import User
from tests.helpers import DEFAULT_PASSWORD

REGISTER_URL = "/api/v1/auth/register"
LOGIN_URL = "/api/v1/auth/login"
REFRESH_URL = "/api/v1/auth/refresh"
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
    assert payload["refresh_token"]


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


async def login(client: AsyncClient, credentials: dict[str, str]) -> dict[str, str]:
    response = await client.post(LOGIN_URL, json=credentials)
    assert response.status_code == 200
    return response.json()


async def test_login_stores_only_a_hash_of_the_refresh_token(
    client: AsyncClient, db_session: AsyncSession, customer_credentials: dict[str, str]
) -> None:
    tokens = await login(client, customer_credentials)

    result = await db_session.execute(select(RefreshToken))
    stored = result.scalars().all()

    assert len(stored) == 1
    assert stored[0].token_hash == hash_refresh_token(tokens["refresh_token"])
    assert tokens["refresh_token"] not in {token.token_hash for token in stored}


async def test_refresh_returns_a_new_token_pair(
    client: AsyncClient, customer_credentials: dict[str, str]
) -> None:
    original = await login(client, customer_credentials)

    response = await client.post(REFRESH_URL, json={"refresh_token": original["refresh_token"]})

    assert response.status_code == 200
    refreshed = response.json()
    assert refreshed["token_type"] == "bearer"
    assert refreshed["refresh_token"] != original["refresh_token"]

    me = await client.get(ME_URL, headers={"Authorization": f"Bearer {refreshed['access_token']}"})
    assert me.status_code == 200


async def test_refresh_revokes_the_old_token(
    client: AsyncClient, db_session: AsyncSession, customer_credentials: dict[str, str]
) -> None:
    original = await login(client, customer_credentials)

    await client.post(REFRESH_URL, json={"refresh_token": original["refresh_token"]})

    result = await db_session.execute(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(original["refresh_token"])
        )
    )
    assert result.scalar_one().revoked_at is not None

    reused = await client.post(REFRESH_URL, json={"refresh_token": original["refresh_token"]})
    assert reused.status_code == 401
    assert reused.json()["error"]["code"] == "invalid_credentials"


async def test_refresh_rejects_unknown_token(client: AsyncClient) -> None:
    response = await client.post(REFRESH_URL, json={"refresh_token": "never-issued"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_refresh_rejects_revoked_token(
    client: AsyncClient, db_session: AsyncSession, customer_credentials: dict[str, str]
) -> None:
    tokens = await login(client, customer_credentials)
    result = await db_session.execute(select(RefreshToken))
    stored = result.scalar_one()
    stored.revoked_at = datetime.now(UTC)
    await db_session.commit()

    response = await client.post(REFRESH_URL, json={"refresh_token": tokens["refresh_token"]})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_refresh_rejects_expired_token(
    client: AsyncClient, db_session: AsyncSession, customer: User
) -> None:
    raw_token = create_refresh_token()
    db_session.add(
        RefreshToken(
            user_id=customer.id,
            token_hash=hash_refresh_token(raw_token),
            expires_at=datetime.now(UTC) - timedelta(minutes=1),
        )
    )
    await db_session.commit()

    response = await client.post(REFRESH_URL, json={"refresh_token": raw_token})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_refresh_rejects_inactive_user(
    client: AsyncClient, db_session: AsyncSession, make_user
) -> None:
    user = await make_user(email="refresh-inactive@example.com")
    tokens = await login(client, {"email": user.email, "password": DEFAULT_PASSWORD})

    user.is_active = False
    await db_session.commit()

    response = await client.post(REFRESH_URL, json={"refresh_token": tokens["refresh_token"]})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "inactive_user"


async def test_refresh_requires_a_token(client: AsyncClient) -> None:
    response = await client.post(REFRESH_URL, json={})

    assert response.status_code == 422
