"""Unit tests for AuthService against an in-memory repository double."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core.exceptions import (
    DuplicateResourceError,
    InactiveUserError,
    InvalidCredentialsError,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_access_token,
    hash_refresh_token,
    verify_password,
)
from app.schemas.user import UserCreate
from app.services.auth_service import AuthService
from tests.helpers import DEFAULT_PASSWORD
from tests.unit.fakes import FakeRefreshTokenRepository, FakeUserRepository


def build_service() -> tuple[AuthService, FakeUserRepository]:
    repository = FakeUserRepository()
    return AuthService(repository, FakeRefreshTokenRepository()), repository


def refresh_repository(service: AuthService) -> FakeRefreshTokenRepository:
    repository = service.refresh_token_repository
    assert isinstance(repository, FakeRefreshTokenRepository)
    return repository


def make_payload(email: str = "user@example.com", password: str = DEFAULT_PASSWORD) -> UserCreate:
    return UserCreate(email=email, password=password, full_name="Example User")


async def test_register_user_hashes_password_and_lowercases_email() -> None:
    service, repository = build_service()

    user = await service.register_user(make_payload(email="MiXeD@Example.com"))

    assert user.email == "mixed@example.com"
    assert user.hashed_password != DEFAULT_PASSWORD
    assert verify_password(DEFAULT_PASSWORD, user.hashed_password)
    assert repository.users[user.id] is user


async def test_register_user_rejects_duplicate_email() -> None:
    service, _ = build_service()
    await service.register_user(make_payload())

    with pytest.raises(DuplicateResourceError):
        await service.register_user(make_payload())


async def test_register_user_rejects_duplicate_email_case_insensitively() -> None:
    service, _ = build_service()
    await service.register_user(make_payload(email="user@example.com"))

    with pytest.raises(DuplicateResourceError):
        await service.register_user(make_payload(email="USER@example.com"))


async def test_authenticate_returns_user_for_valid_credentials() -> None:
    service, _ = build_service()
    registered = await service.register_user(make_payload())

    authenticated = await service.authenticate("user@example.com", DEFAULT_PASSWORD)

    assert authenticated.id == registered.id


async def test_authenticate_rejects_wrong_password() -> None:
    service, _ = build_service()
    await service.register_user(make_payload())

    with pytest.raises(InvalidCredentialsError):
        await service.authenticate("user@example.com", "wrong-password")


async def test_authenticate_rejects_unknown_email() -> None:
    service, _ = build_service()

    with pytest.raises(InvalidCredentialsError):
        await service.authenticate("nobody@example.com", DEFAULT_PASSWORD)


async def test_authenticate_rejects_inactive_user() -> None:
    service, repository = build_service()
    user = await service.register_user(make_payload())
    repository.users[user.id].is_active = False

    with pytest.raises(InactiveUserError):
        await service.authenticate("user@example.com", DEFAULT_PASSWORD)


async def test_login_returns_token_for_the_user() -> None:
    service, _ = build_service()
    user = await service.register_user(make_payload())

    token_response = await service.login("user@example.com", DEFAULT_PASSWORD)

    assert token_response.token_type == "bearer"
    assert decode_access_token(token_response.access_token)["sub"] == str(user.id)
    assert token_response.refresh_token


async def test_login_stores_only_a_hash_of_the_refresh_token() -> None:
    service, _ = build_service()
    user = await service.register_user(make_payload())

    token_response = await service.login("user@example.com", DEFAULT_PASSWORD)

    stored = refresh_repository(service).tokens
    assert len(stored) == 1
    assert stored[0].user_id == user.id
    assert stored[0].token_hash == hash_refresh_token(token_response.refresh_token)
    assert stored[0].token_hash != token_response.refresh_token
    assert stored[0].revoked_at is None
    assert stored[0].expires_at > datetime.now(UTC)


async def test_refresh_rotates_tokens_and_revokes_the_old_one() -> None:
    service, _ = build_service()
    user = await service.register_user(make_payload())
    original = await service.login("user@example.com", DEFAULT_PASSWORD)

    refreshed = await service.refresh_access_token(original.refresh_token)

    assert refreshed.refresh_token != original.refresh_token
    assert decode_access_token(refreshed.access_token)["sub"] == str(user.id)

    tokens = refresh_repository(service).tokens
    assert len(tokens) == 2
    old = next(
        token for token in tokens if token.token_hash == hash_refresh_token(original.refresh_token)
    )
    assert old.revoked_at is not None

    with pytest.raises(InvalidCredentialsError):
        await service.refresh_access_token(original.refresh_token)


async def test_refresh_rejects_unknown_token() -> None:
    service, _ = build_service()

    with pytest.raises(InvalidCredentialsError):
        await service.refresh_access_token("never-issued")


async def test_refresh_rejects_revoked_token() -> None:
    service, _ = build_service()
    user = await service.register_user(make_payload())
    raw = create_refresh_token()
    refresh_repository(service).add(
        user_id=user.id,
        token_hash=hash_refresh_token(raw),
        expires_at=datetime.now(UTC) + timedelta(days=1),
        revoked_at=datetime.now(UTC),
    )

    with pytest.raises(InvalidCredentialsError):
        await service.refresh_access_token(raw)


async def test_refresh_rejects_expired_token_without_issuing_a_new_one() -> None:
    service, _ = build_service()
    user = await service.register_user(make_payload())
    raw = create_refresh_token()
    refresh_repository(service).add(
        user_id=user.id,
        token_hash=hash_refresh_token(raw),
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )

    with pytest.raises(InvalidCredentialsError):
        await service.refresh_access_token(raw)

    assert len(refresh_repository(service).tokens) == 1


async def test_refresh_rejects_deleted_user() -> None:
    service, repository = build_service()
    await service.register_user(make_payload())
    original = await service.login("user@example.com", DEFAULT_PASSWORD)
    repository.users.clear()

    with pytest.raises(InvalidCredentialsError):
        await service.refresh_access_token(original.refresh_token)

    assert refresh_repository(service).tokens[0].revoked_at is None


async def test_refresh_rejects_inactive_user() -> None:
    service, repository = build_service()
    user = await service.register_user(make_payload())
    original = await service.login("user@example.com", DEFAULT_PASSWORD)
    repository.users[user.id].is_active = False

    with pytest.raises(InactiveUserError):
        await service.refresh_access_token(original.refresh_token)


async def test_get_current_user_returns_user_for_valid_token() -> None:
    service, _ = build_service()
    user = await service.register_user(make_payload())

    resolved = await service.get_current_user(create_access_token(user.id))

    assert resolved.id == user.id


async def test_get_current_user_rejects_malformed_token() -> None:
    service, _ = build_service()

    with pytest.raises(InvalidCredentialsError):
        await service.get_current_user("not-a-jwt")


async def test_get_current_user_rejects_non_uuid_subject() -> None:
    service, _ = build_service()
    token = create_access_token(uuid4())
    # Re-encode with a subject that is not a UUID.
    import jwt

    from app.core.config import get_settings

    settings = get_settings()
    payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    payload["sub"] = "not-a-uuid"
    forged = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)

    with pytest.raises(InvalidCredentialsError):
        await service.get_current_user(forged)


async def test_get_current_user_rejects_expired_token() -> None:
    service, _ = build_service()
    user = await service.register_user(make_payload())
    token = create_access_token(user.id, expires_delta=timedelta(seconds=-5))

    with pytest.raises(InvalidCredentialsError):
        await service.get_current_user(token)


async def test_get_current_user_rejects_deleted_user() -> None:
    service, repository = build_service()
    user = await service.register_user(make_payload())
    repository.users.clear()

    with pytest.raises(InvalidCredentialsError):
        await service.get_current_user(create_access_token(user.id))


async def test_get_current_user_rejects_inactive_user() -> None:
    service, repository = build_service()
    user = await service.register_user(make_payload())
    repository.users[user.id].is_active = False

    with pytest.raises(InactiveUserError):
        await service.get_current_user(create_access_token(user.id))
