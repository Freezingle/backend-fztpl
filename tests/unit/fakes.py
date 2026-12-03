"""In-memory repository doubles for pure service-layer unit tests."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.models.booking import Booking, BookingStatus
from app.models.refresh_token import RefreshToken
from app.models.service import Service
from app.models.user import User, UserRole

BLOCKING_STATUSES = {
    BookingStatus.PENDING,
    BookingStatus.CONFIRMED,
    BookingStatus.IN_PROGRESS,
}


def _now() -> datetime:
    return datetime.now(UTC)


class FakeUserRepository:
    def __init__(self) -> None:
        self.users: dict[UUID, User] = {}

    async def get_by_id(self, user_id: UUID) -> User | None:
        return self.users.get(user_id)

    async def get_by_email(self, email: str) -> User | None:
        normalized = email.lower()
        return next((user for user in self.users.values() if user.email == normalized), None)

    async def create(
        self,
        *,
        email: str,
        hashed_password: str,
        full_name: str | None,
    ) -> User:
        user = User(
            id=uuid4(),
            email=email.lower(),
            hashed_password=hashed_password,
            full_name=full_name,
            role=UserRole.CUSTOMER,
            is_active=True,
            is_superuser=False,
            created_at=_now(),
            updated_at=_now(),
        )
        self.users[user.id] = user
        return user


class FakeRefreshTokenRepository:
    def __init__(self) -> None:
        self.tokens: list[RefreshToken] = []

    def add(
        self,
        *,
        user_id: UUID,
        token_hash: str,
        expires_at: datetime,
        revoked_at: datetime | None = None,
    ) -> RefreshToken:
        token = RefreshToken(
            id=uuid4(),
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
            revoked_at=revoked_at,
            created_at=_now(),
        )
        self.tokens.append(token)
        return token

    async def create(
        self,
        *,
        user_id: UUID,
        token_hash: str,
        expires_at: datetime,
    ) -> RefreshToken:
        return self.add(user_id=user_id, token_hash=token_hash, expires_at=expires_at)

    async def get_by_hash(self, token_hash: str) -> RefreshToken | None:
        return next((token for token in self.tokens if token.token_hash == token_hash), None)

    async def revoke(self, token: RefreshToken) -> None:
        token.revoked_at = _now()


class FakeServiceRepository:
    def __init__(self) -> None:
        self.services: list[Service] = []
        self.deleted: list[Service] = []
        self.last_list_kwargs: dict[str, object] = {}

    def add(self, **overrides: object) -> Service:
        data: dict[str, object] = {
            "name": "Deep Tissue Massage",
            "description": None,
            "price": 75,
            "duration_minutes": 60,
            "is_active": True,
        }
        data.update(overrides)
        service = Service(
            id=uuid4(),
            created_at=_now(),
            updated_at=_now(),
            **data,
        )
        self.services.append(service)
        return service

    async def get_by_id(self, service_id: UUID) -> Service | None:
        return next((service for service in self.services if service.id == service_id), None)

    async def list(
        self,
        *,
        offset: int = 0,
        limit: int = 20,
        search: str | None = None,
        active_only: bool = True,
    ) -> list[Service]:
        self.last_list_kwargs = {
            "offset": offset,
            "limit": limit,
            "search": search,
            "active_only": active_only,
        }
        rows = list(self.services)
        if active_only:
            rows = [service for service in rows if service.is_active]
        if search:
            needle = search.lower()
            rows = [service for service in rows if needle in service.name.lower()]
        return rows[offset : offset + limit]

    async def create(self, **data: object) -> Service:
        service = Service(
            id=uuid4(),
            created_at=_now(),
            updated_at=_now(),
            is_active=True,
            **data,
        )
        self.services.append(service)
        return service

    async def update(self, service: Service, data: dict[str, object]) -> Service:
        for key, value in data.items():
            setattr(service, key, value)
        service.updated_at = _now()
        return service

    async def delete(self, service: Service) -> None:
        self.services.remove(service)
        self.deleted.append(service)


class FakeBookingRepository:
    def __init__(self) -> None:
        self.bookings: list[Booking] = []
        self.services: dict[UUID, Service] = {}
        self.forced_active: bool | None = None
        self.last_get_by_id_kwargs: dict[str, object] = {}
        self.service_active_calls: list[tuple[UUID, bool]] = []

    def add_service(self, service: Service) -> Service:
        self.services[service.id] = service
        return service

    def add_booking(self, **overrides: object) -> Booking:
        data: dict[str, object] = {
            "customer_id": uuid4(),
            "service_id": uuid4(),
            "service_name": "Deep Tissue Massage",
            "price": 75,
            "duration_minutes": 60,
            "scheduled_at": _now(),
            "ends_at": _now(),
            "notes": None,
            "status": BookingStatus.PENDING,
        }
        data.update(overrides)
        booking = Booking(
            id=uuid4(),
            created_at=_now(),
            updated_at=_now(),
            **data,
        )
        self.bookings.append(booking)
        return booking

    async def lock_active_service(self, service_id: UUID) -> Service | None:
        service = self.services.get(service_id)
        if service is None:
            return None
        if self.forced_active is not None:
            return service if self.forced_active else None
        return service if service.is_active else None

    async def has_overlap(
        self, service_id: UUID, scheduled_at: datetime, ends_at: datetime
    ) -> bool:
        for booking in self.bookings:
            if booking.service_id != service_id:
                continue
            if booking.status not in BLOCKING_STATUSES:
                continue
            if booking.scheduled_at < ends_at and booking.ends_at > scheduled_at:
                return True
        return False

    async def create(self, **data: object) -> Booking:
        booking = Booking(id=uuid4(), created_at=_now(), updated_at=_now(), **data)
        self.bookings.append(booking)
        return booking

    async def get_by_id(
        self,
        booking_id: UUID,
        customer_id: UUID | None = None,
        for_update: bool = False,
    ) -> Booking | None:
        self.last_get_by_id_kwargs = {
            "booking_id": booking_id,
            "customer_id": customer_id,
            "for_update": for_update,
        }
        for booking in self.bookings:
            if booking.id != booking_id:
                continue
            if customer_id is not None and booking.customer_id != customer_id:
                return None
            return booking
        return None

    async def list_for_customer(
        self,
        customer_id: UUID,
        offset: int,
        limit: int,
        status: BookingStatus | None = None,
    ) -> list[Booking]:
        rows = [booking for booking in self.bookings if booking.customer_id == customer_id]
        if status is not None:
            rows = [booking for booking in rows if booking.status == status]
        return rows[offset : offset + limit]

    async def list_all(
        self,
        offset: int,
        limit: int,
        status: BookingStatus | None = None,
        service_id: UUID | None = None,
    ) -> list[Booking]:
        rows = list(self.bookings)
        if status is not None:
            rows = [booking for booking in rows if booking.status == status]
        if service_id is not None:
            rows = [booking for booking in rows if booking.service_id == service_id]
        return rows[offset : offset + limit]

    async def list_for_service(
        self,
        service_id: UUID,
        *,
        for_update: bool = False,
    ) -> list[Booking]:
        return [booking for booking in self.bookings if booking.service_id == service_id]

    async def set_service_active(self, service_id: UUID, is_active: bool) -> None:
        self.service_active_calls.append((service_id, is_active))
        service = self.services.get(service_id)
        if service is not None:
            service.is_active = is_active

    async def update_status(self, booking: Booking, status: BookingStatus) -> Booking:
        booking.status = status
        booking.updated_at = _now()
        return booking
