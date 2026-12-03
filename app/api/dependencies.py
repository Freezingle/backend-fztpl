from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ForbiddenError, InvalidCredentialsError
from app.db.session import get_db_session
from app.models.user import User, UserRole
from app.repositories.booking_repository import BookingRepository
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.service_repository import ServiceRepository
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService
from app.services.booking_service import BookingService
from app.services.service_service import ServiceService

bearer_scheme = HTTPBearer(auto_error=False)


async def get_user_repository(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AsyncIterator[UserRepository]:
    yield UserRepository(session)


async def get_service_repository(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AsyncIterator[ServiceRepository]:
    yield ServiceRepository(session)


async def get_auth_service(
    user_repository: Annotated[UserRepository, Depends(get_user_repository)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AsyncIterator[AuthService]:
    refresh_token_repository = RefreshTokenRepository(session)

    yield AuthService(
        user_repository=user_repository,
        refresh_token_repository=refresh_token_repository,
    )


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> User:
    if credentials is None:
        raise InvalidCredentialsError("Not authenticated")
    return await auth_service.get_current_user(credentials.credentials)


async def get_current_admin(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    if current_user.role != UserRole.ADMIN:
        raise ForbiddenError()
    return current_user


async def get_booking_repository(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AsyncIterator[BookingRepository]:
    yield BookingRepository(session)


async def get_booking_service(
    repository: Annotated[BookingRepository, Depends(get_booking_repository)],
) -> AsyncIterator[BookingService]:
    yield BookingService(repository)


async def get_service_service(
    repository: Annotated[
        ServiceRepository,
        Depends(get_service_repository),
    ],
    booking_repository: Annotated[
        BookingRepository,
        Depends(get_booking_repository),
    ],
    booking_service: Annotated[BookingService, Depends(get_booking_service)],
) -> AsyncIterator[ServiceService]:
    # Every dependency above shares the request-scoped session, so deleting a
    # service and cancelling its bookings happen in one transaction.
    yield ServiceService(repository, booking_repository, booking_service)
