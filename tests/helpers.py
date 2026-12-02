"""Shared, fixture-friendly builders used across the test suite."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, hash_password
from app.models.booking import Booking, BookingStatus
from app.models.service import Service
from app.models.user import User, UserRole

DEFAULT_PASSWORD = "Str0ng-Passw0rd!"

# Argon2 is intentionally slow, so hash each password once per test session.
_PASSWORD_HASH_CACHE: dict[str, str] = {}


def password_hash(password: str = DEFAULT_PASSWORD) -> str:
    if password not in _PASSWORD_HASH_CACHE:
        _PASSWORD_HASH_CACHE[password] = hash_password(password)
    return _PASSWORD_HASH_CACHE[password]


def bearer_headers(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def future_slot(*, minutes: int = 60, base: datetime | None = None) -> datetime:
    moment = base or datetime.now(UTC)
    return (moment + timedelta(minutes=minutes)).replace(microsecond=0)


async def create_user(
    session: AsyncSession,
    *,
    email: str = "customer@example.com",
    password: str = DEFAULT_PASSWORD,
    full_name: str | None = "Test User",
    role: UserRole = UserRole.CUSTOMER,
    is_active: bool = True,
    is_superuser: bool | None = None,
) -> User:
    user = User(
        email=email.lower(),
        hashed_password=password_hash(password),
        full_name=full_name,
        role=role,
        is_active=is_active,
        is_superuser=(role is UserRole.ADMIN) if is_superuser is None else is_superuser,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def create_service(
    session: AsyncSession,
    *,
    name: str = "Deep Tissue Massage",
    description: str | None = "A relaxing sixty minute session",
    price: Decimal = Decimal("75.00"),
    duration_minutes: int = 60,
    is_active: bool = True,
) -> Service:
    service = Service(
        name=name,
        description=description,
        price=price,
        duration_minutes=duration_minutes,
        is_active=is_active,
    )
    session.add(service)
    await session.commit()
    await session.refresh(service)
    return service


async def create_booking(
    session: AsyncSession,
    *,
    customer: User,
    service: Service,
    scheduled_at: datetime | None = None,
    status: BookingStatus = BookingStatus.PENDING,
    notes: str | None = None,
) -> Booking:
    start = scheduled_at or future_slot(minutes=90)
    booking = Booking(
        customer_id=customer.id,
        service_id=service.id,
        service_name=service.name,
        price=service.price,
        duration_minutes=service.duration_minutes,
        scheduled_at=start,
        ends_at=start + timedelta(minutes=service.duration_minutes),
        notes=notes,
        status=status,
    )
    session.add(booking)
    await session.commit()
    await session.refresh(booking)
    return booking
