from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.core.exceptions import AppError, NotFoundError
from app.models.booking import Booking, BookingStatus
from app.repositories.booking_repository import BookingRepository
from app.repositories.service_repository import ServiceRepository


class BookingService:
    ALLOWED_TRANSITIONS = {
        BookingStatus.PENDING: {
            BookingStatus.CONFIRMED,
            BookingStatus.CANCELLED,
        },
        BookingStatus.CONFIRMED: {
            BookingStatus.IN_PROGRESS,
            BookingStatus.CANCELLED,
        },
        BookingStatus.IN_PROGRESS: {
            BookingStatus.COMPLETED,
        },
        BookingStatus.COMPLETED: set(),
        BookingStatus.CANCELLED: set(),
    }

    def __init__(
        self,
        repository: BookingRepository,
        service_repository: ServiceRepository,
    ):
        self.repository = repository
        self.service_repository = service_repository

    async def create_booking(
        self,
        customer_id: UUID,
        service_id: UUID,
        scheduled_at: datetime,
        notes: str | None = None,
    ) -> Booking:
        service = await self.repository.lock_active_service(service_id)

        if service is None:
            raise NotFoundError("Active service not found")

        if scheduled_at.tzinfo is None or scheduled_at.utcoffset() is None:
            raise AppError(
                "Booking time must include timezone information",
                422,
                "invalid_booking_time",
            )

        now = datetime.now(UTC)

        if scheduled_at.astimezone(UTC) <= now:
            raise AppError(
                "Booking must be scheduled in the future",
                422,
                "invalid_booking_time",
            )

        ends_at = scheduled_at + timedelta(minutes=service.duration_minutes)

        if await self.repository.has_overlap(
            service_id,
            scheduled_at,
            ends_at,
        ):
            raise AppError(
                "This service is already booked for the selected time",
                409,
                "booking_conflict",
            )

        booking = await self.repository.create(
            customer_id=customer_id,
            service_id=service.id,
            service_name=service.name,
            price=service.price,
            duration_minutes=service.duration_minutes,
            scheduled_at=scheduled_at,
            ends_at=ends_at,
            notes=notes,
            status=BookingStatus.CONFIRMED,
        )

        await self.service_repository.update(
            service,
            {"is_active": False},
        )

        return booking

    async def _cancel_booking(self, booking: Booking) -> Booking:
        if BookingStatus.CANCELLED not in self.ALLOWED_TRANSITIONS[booking.status]:
            raise AppError(
                f"Booking cannot be cancelled from {booking.status.value} status",
                409,
                "invalid_status_transition",
            )

        booking = await self.repository.update_status(
            booking,
            BookingStatus.CANCELLED,
        )

        service = await self.service_repository.get_by_id(booking.service_id)

        if service is not None and not service.is_active:
            await self.service_repository.update(
                service,
                {"is_active": True},
            )

        return booking

    async def cancel_booking(
        self,
        booking_id: UUID,
        customer_id: UUID,
    ) -> Booking:
        """Allow a customer to cancel only their own booking."""

        booking = await self.repository.get_by_id(
            booking_id,
            customer_id=customer_id,
            for_update=True,
        )

        if booking is None:
            raise NotFoundError("Booking not found")

        return await self._cancel_booking(booking)

    async def admin_cancel_booking(
        self,
        booking_id: UUID,
    ) -> Booking:
        """Allow an admin to cancel any eligible booking."""

        booking = await self.repository.get_by_id(
            booking_id,
            for_update=True,
        )

        if booking is None:
            raise NotFoundError("Booking not found")

        return await self._cancel_booking(booking)

    async def update_booking_status(
        self,
        booking_id: UUID,
        new_status: BookingStatus,
    ) -> Booking:
        booking = await self.repository.get_by_id(
            booking_id,
            for_update=True,
        )

        if booking is None:
            raise NotFoundError("Booking not found")

        allowed = self.ALLOWED_TRANSITIONS[booking.status]

        if new_status not in allowed:
            raise AppError(
                f"Cannot change booking status from {booking.status.value} to {new_status.value}",
                409,
                "invalid_status_transition",
            )

        return await self.repository.update_status(
            booking,
            new_status,
        )

    async def get_customer_bookings(
        self,
        customer_id: UUID,
        offset: int = 0,
        limit: int = 20,
        status: BookingStatus | None = None,
    ) -> list[Booking]:
        return await self.repository.list_for_customer(
            customer_id,
            offset,
            limit,
            status,
        )

    async def get_all_bookings(
        self,
        offset: int = 0,
        limit: int = 20,
        status: BookingStatus | None = None,
        service_id: UUID | None = None,
    ) -> list[Booking]:
        return await self.repository.list_all(
            offset,
            limit,
            status,
            service_id,
        )
