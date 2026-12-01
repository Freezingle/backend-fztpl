
from datetime import UTC, datetime,timedelta
from uuid import UUID

from app.core.exceptions import AppError, NotFoundError
from app.models.booking import Booking, BookingStatus
from app.repositories.booking_repository import BookingRepository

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

    def __init__(self, repository: BookingRepository):
        self.repository = repository

    async def create_booking(
        self,
        customer_id: UUID,
        service_id: UUID,
        scheduled_at: datetime,
        notes: str | None = None,
    ) -> Booking:
        # Lock the service row to serialize booking requests for this service.
        service = await self.repository.lock_active_service(service_id)

        if service is None:
            raise NotFoundError("Active service not found")

        now = datetime.now(UTC)

        if scheduled_at.astimezone(UTC) <= now:
            raise AppError(
                "Booking must be scheduled in the future",
                422,
                "invalid_booking_time",
            )

        ends_at = scheduled_at + timedelta(minutes=service.duration_minutes)

        # Check for overlapping bookings.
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

        return await self.repository.create(
            customer_id=customer_id,
            service_id=service.id,
            service_name=service.name,
            price=service.price,
            duration_minutes=service.duration_minutes,
            scheduled_at=scheduled_at,
            ends_at=ends_at,
            notes=notes,
            status=BookingStatus.PENDING,
        )

    async def cancel_booking(
        self,
        booking_id: UUID,
        customer_id: UUID,
    ) -> Booking:
        booking = await self.repository.get_by_id(
            booking_id,
            customer_id=customer_id,
            for_update=True,
        )

        if booking is None:
            raise NotFoundError("Booking not found")

        if BookingStatus.CANCELLED not in self.ALLOWED_TRANSITIONS[booking.status]:
            raise AppError(
                f"Booking cannot be cancelled from {booking.status.value} status",
                409,
                "invalid_status_transition",
            )

        return await self.repository.update_status(
            booking,
            BookingStatus.CANCELLED,
        )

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
                f"Cannot change booking status from "
                f"{booking.status.value} to {new_status.value}",
                409,
                "invalid_status_transition",
            )

        return await self.repository.update_status(booking, new_status)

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
