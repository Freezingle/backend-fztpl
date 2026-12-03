import logging
from datetime import UTC, datetime
from uuid import UUID

import jwt

from app.core.exceptions import (
    DuplicateResourceError,
    InactiveUserError,
    InvalidCredentialsError,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_access_token,
    get_refresh_token_expiry,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models.user import User
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.user_repository import UserRepository
from app.schemas.auth import TokenResponse
from app.schemas.user import UserCreate

logger = logging.getLogger(__name__)


class AuthService:
    def __init__(
        self,
        user_repository: UserRepository,
        refresh_token_repository: RefreshTokenRepository,
    ) -> None:
        self.user_repository = user_repository
        self.refresh_token_repository = refresh_token_repository

    async def register_user(self, user_create: UserCreate) -> User:
        existing_user = await self.user_repository.get_by_email(str(user_create.email))

        if existing_user is not None:
            raise DuplicateResourceError("A user with this email already exists")

        return await self.user_repository.create(
            email=str(user_create.email),
            hashed_password=hash_password(user_create.password),
            full_name=user_create.full_name,
        )

    async def authenticate(self, email: str, password: str) -> User:
        user = await self.user_repository.get_by_email(email)

        if user is None or not verify_password(
            password,
            user.hashed_password,
        ):
            raise InvalidCredentialsError()

        if not user.is_active:
            raise InactiveUserError()

        return user

    async def login(self, email: str, password: str) -> TokenResponse:
        user = await self.authenticate(email, password)

        access_token = create_access_token(user.id)
        refresh_token = create_refresh_token()

        await self.refresh_token_repository.create(
            user_id=user.id,
            token_hash=hash_refresh_token(refresh_token),
            expires_at=get_refresh_token_expiry(),
        )

        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
        )

    async def refresh_access_token(
        self,
        refresh_token: str,
    ) -> TokenResponse:
        token_hash = hash_refresh_token(refresh_token)

        stored_token = await self.refresh_token_repository.get_by_hash(token_hash)

        if stored_token is None:
            raise InvalidCredentialsError("Invalid refresh token")

        if stored_token.revoked_at is not None:
            raise InvalidCredentialsError("Refresh token has been revoked")

        expires_at = stored_token.expires_at

        # SQLite drops the timezone, so normalise before comparing.
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)

        if expires_at <= datetime.now(UTC):
            raise InvalidCredentialsError("Refresh token has expired")

        user = await self.user_repository.get_by_id(stored_token.user_id)

        if user is None:
            raise InvalidCredentialsError("Invalid refresh token")

        if not user.is_active:
            raise InactiveUserError()

        # Revoke the old refresh token.
        await self.refresh_token_repository.revoke(stored_token)

        # Generate a new token pair.
        new_refresh_token = create_refresh_token()
        new_access_token = create_access_token(user.id)

        await self.refresh_token_repository.create(
            user_id=user.id,
            token_hash=hash_refresh_token(new_refresh_token),
            expires_at=get_refresh_token_expiry(),
        )

        return TokenResponse(
            access_token=new_access_token,
            refresh_token=new_refresh_token,
        )

    async def get_current_user(self, token: str) -> User:
        try:
            payload = decode_access_token(token)
            subject = payload.get("sub")

            if not isinstance(subject, str):
                raise InvalidCredentialsError()

            user_id = UUID(subject)

        except (ValueError, jwt.InvalidTokenError) as exc:
            raise InvalidCredentialsError("Could not validate credentials") from exc

        user = await self.user_repository.get_by_id(user_id)

        if user is None:
            raise InvalidCredentialsError("Could not validate credentials")

        if not user.is_active:
            raise InactiveUserError()

        return user
