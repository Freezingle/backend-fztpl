"""Security tests for authentication and token handling."""

from datetime import UTC, datetime, timedelta

import jwt
from httpx import AsyncClient

from app.core.config import get_settings
from app.core.security import create_access_token, create_refresh_token
from app.models.user import User

ME_URL = "/api/v1/auth/me"


def forge(
    payload: dict[str, object], *, secret: str | None = None, algorithm: str = "HS256"
) -> str:
    settings = get_settings()
    body = {"exp": datetime.now(UTC) + timedelta(minutes=5), **payload}
    return jwt.encode(
        body,
        settings.jwt_secret_key if secret is None else secret,
        algorithm=algorithm,
    )


async def test_expired_token_is_rejected(client: AsyncClient, customer: User) -> None:
    token = create_access_token(customer.id, expires_delta=timedelta(seconds=-1))

    response = await client.get(ME_URL, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_token_signed_with_wrong_secret_is_rejected(
    client: AsyncClient, customer: User
) -> None:
    token = forge({"sub": str(customer.id)}, secret="attacker-controlled-secret-0123456789")

    response = await client.get(ME_URL, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


async def test_unsigned_token_is_rejected(client: AsyncClient, customer: User) -> None:
    token = forge({"sub": str(customer.id)}, secret="", algorithm="none")

    response = await client.get(ME_URL, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


async def test_tampered_token_is_rejected(client: AsyncClient, customer: User) -> None:
    token = create_access_token(customer.id)
    header, payload, _signature = token.split(".")

    response = await client.get(
        ME_URL, headers={"Authorization": f"Bearer {header}.{payload}.forged"}
    )

    assert response.status_code == 401


async def test_token_without_subject_is_rejected(client: AsyncClient) -> None:
    response = await client.get(ME_URL, headers={"Authorization": f"Bearer {forge({})}"})

    assert response.status_code == 401


async def test_token_with_non_uuid_subject_is_rejected(client: AsyncClient) -> None:
    response = await client.get(
        ME_URL, headers={"Authorization": f"Bearer {forge({'sub': 'admin'})}"}
    )

    assert response.status_code == 401


async def test_token_for_deleted_user_is_rejected(
    client: AsyncClient, customer: User, db_session
) -> None:
    token = create_access_token(customer.id)
    await db_session.delete(customer)
    await db_session.commit()

    response = await client.get(ME_URL, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_token_for_inactive_user_is_rejected(client: AsyncClient, make_user) -> None:
    inactive = await make_user(email="deactivated@example.com", is_active=False)
    token = create_access_token(inactive.id)

    response = await client.get(ME_URL, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "inactive_user"


async def test_missing_authorization_header_is_rejected(client: AsyncClient) -> None:
    assert (await client.get(ME_URL)).status_code == 401


async def test_non_bearer_scheme_is_rejected(client: AsyncClient, customer: User) -> None:
    response = await client.get(
        ME_URL,
        headers={"Authorization": "Basic dXNlcjpwYXNzd29yZA=="},
    )

    assert response.status_code == 401


async def test_malformed_bearer_value_is_rejected(client: AsyncClient) -> None:
    response = await client.get(ME_URL, headers={"Authorization": "Bearer"})

    assert response.status_code == 401


async def test_refresh_token_cannot_be_used_as_a_bearer_token(client: AsyncClient) -> None:
    refresh_token = create_refresh_token()

    response = await client.get(ME_URL, headers={"Authorization": f"Bearer {refresh_token}"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_token_is_not_accepted_from_query_string(client: AsyncClient, customer: User) -> None:
    token = create_access_token(customer.id)

    response = await client.get(ME_URL, params={"token": token})

    assert response.status_code == 401


async def test_login_does_not_reveal_whether_an_account_exists(
    client: AsyncClient, customer_credentials: dict[str, str]
) -> None:
    unknown = await client.post(
        "/api/v1/auth/login",
        json={"email": "does-not-exist@example.com", "password": customer_credentials["password"]},
    )
    wrong_password = await client.post(
        "/api/v1/auth/login",
        json={**customer_credentials, "password": "Wrong-Password-123"},
    )

    assert unknown.status_code == wrong_password.status_code == 401
    assert unknown.json() == wrong_password.json()


async def test_login_and_register_never_return_password_material(
    client: AsyncClient, customer_credentials: dict[str, str]
) -> None:
    login = await client.post("/api/v1/auth/login", json=customer_credentials)
    me = await client.get(
        ME_URL, headers={"Authorization": f"Bearer {login.json()['access_token']}"}
    )
    registration = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "fresh@example.com",
            "password": customer_credentials["password"],
            "full_name": "Fresh",
        },
    )

    for response in (login, me, registration):
        body = response.text
        assert "hashed_password" not in body
        assert customer_credentials["password"] not in body
