"""Unit tests for password hashing and JWT handling."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    get_refresh_token_expiry,
    hash_password,
    verify_password,
)


def test_password_hash_roundtrip() -> None:
    hashed = hash_password("Str0ng-Passw0rd!")

    assert hashed != "Str0ng-Passw0rd!"
    assert verify_password("Str0ng-Passw0rd!", hashed) is True


def test_password_hash_is_salted() -> None:
    first = hash_password("Str0ng-Passw0rd!")
    second = hash_password("Str0ng-Passw0rd!")

    assert first != second
    assert verify_password("Str0ng-Passw0rd!", first)
    assert verify_password("Str0ng-Passw0rd!", second)


def test_verify_password_rejects_wrong_password() -> None:
    hashed = hash_password("Str0ng-Passw0rd!")

    assert verify_password("wrong-password", hashed) is False


def test_access_token_contains_subject_and_expiry() -> None:
    user_id = uuid4()

    token = create_access_token(user_id)
    payload = decode_access_token(token)

    assert payload["sub"] == str(user_id)
    assert "exp" in payload
    assert "iat" in payload


def test_access_token_uses_configured_lifetime() -> None:
    settings = get_settings()

    token = create_access_token(uuid4())
    payload = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
    )

    expires_at = datetime.fromtimestamp(payload["exp"], tz=UTC)
    issued_at = datetime.fromtimestamp(payload["iat"], tz=UTC)
    delta = expires_at - issued_at

    assert (
        timedelta(minutes=settings.access_token_expire_minutes) - timedelta(seconds=5)
        < delta
        < timedelta(minutes=settings.access_token_expire_minutes) + timedelta(seconds=5)
    )


def test_access_token_honours_custom_expiry() -> None:
    token = create_access_token(uuid4(), expires_delta=timedelta(minutes=5))
    payload = decode_access_token(token)

    expires_at = datetime.fromtimestamp(payload["exp"], tz=UTC)
    now = datetime.now(UTC)

    assert timedelta(minutes=4) < expires_at - now < timedelta(minutes=6)


def test_expired_token_is_rejected() -> None:
    token = create_access_token(uuid4(), expires_delta=timedelta(seconds=-1))

    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token)


def test_refresh_token_expiry_uses_configured_lifetime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REFRESH_TOKEN_EXPIRE_DAYS", "3")
    get_settings.cache_clear()

    expires_at = get_refresh_token_expiry()

    delta = expires_at - datetime.now(UTC)
    assert (
        timedelta(days=3) - timedelta(seconds=5) < delta < timedelta(days=3) + timedelta(seconds=5)
    )


def test_token_signed_with_another_secret_is_rejected() -> None:
    forged = jwt.encode(
        {"sub": str(uuid4()), "exp": datetime.now(UTC) + timedelta(minutes=5)},
        "a-completely-different-secret-value-1234",
        algorithm="HS256",
    )

    with pytest.raises(jwt.InvalidSignatureError):
        decode_access_token(forged)


def test_tampered_token_is_rejected() -> None:
    token = create_access_token(uuid4())
    header, payload, signature = token.split(".")

    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(f"{header}.{payload}.{signature[:-3]}abc")


def test_unsigned_token_is_rejected() -> None:
    token = jwt.encode(
        {"sub": str(uuid4()), "exp": datetime.now(UTC) + timedelta(minutes=5)},
        "",
        algorithm="none",
    )

    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(token)
