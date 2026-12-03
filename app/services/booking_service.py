import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.core.exceptions import AppError, NotFoundError
from app.models.booking import Booking, BookingStatus
from app.repositories.booking_repository import BookingRepository

logger = logging.getLogger(__name__)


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
        service = await self.repository.lock_active_service(service_id)

        if service is None:
            logger.warning(
                "Booking rejected for customer %s: service %s is unavailable",
                customer_id,
                service_id,
            )
            raise NotFoundError("Active service not found")

        if scheduled_at.tzinfo is None or scheduled_at.utcoffset() is None:
            logger.warning(
                "Booking rejected for customer %s: timezone missing from %s",
                customer_id,
                scheduled_at,
            )
            raise AppError(
                "Booking time must include timezone information",
                422,
                "invalid_booking_time",
            )

        now = datetime.now(UTC)

        if scheduled_at.astimezone(UTC) <= now:
            logger.warning(
                "Booking rejected for customer %s: %s is not in the future",
                customer_id,
                scheduled_at,
            )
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
            logger.warning(
                "Booking conflict for service %s at %s",
                service_id,
                scheduled_at,
            )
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
            status=BookingStatus.PENDING,
        )

        # The service is now taken, so make it unavailable for other bookings.
        await self.repository.set_service_active(service.id, False)

        logger.info(
            "Created booking %s for customer %s (service %s, %s to %s); service set to inactive",
            booking.id,
            customer_id,
            service.id,
            scheduled_at,
            ends_at,
        )
        return booking

    async def _cancel_booking(
        self,
        booking: Booking,
        reactivate_service: bool = True,
    ) -> Booking:
        if BookingStatus.CANCELLED not in self.ALLOWED_TRANSITIONS[booking.status]:
            logger.warning(
                "Cancellation rejected for booking %s in %s status",
                booking.id,
                booking.status.value,
            )
            raise AppError(
                f"Booking cannot be cancelled from {booking.status.value} status",
                409,
                "invalid_status_transition",
            )

        cancelled = await self.repository.update_status(
            booking,
            BookingStatus.CANCELLED,
        )

        # The service is free again, so make it bookable.
        if reactivate_service and cancelled.service_id is not None:
            await self.repository.set_service_active(cancelled.service_id, True)
            logger.info(
                "Cancelled booking %s; service %s set to active",
                cancelled.id,
                cancelled.service_id,
            )
        else:
            logger.info("Cancelled booking %s", cancelled.id)

        return cancelled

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
            logger.warning(
                "Booking %s not found for customer %s",
                booking_id,
                customer_id,
            )
            raise NotFoundError("Booking not found")

        return await self._cancel_booking(booking)

    async def admin_cancel_booking(
        self,
        booking_id: UUID,
        reactivate_service: bool = True,
    ) -> Booking:
        """Allow an admin to cancel any eligible booking.

        Pass reactivate_service=False when the service is being deleted, so the
        cancellation does not switch the service back on.
        """

        booking = await self.repository.get_by_id(
            booking_id,
            for_update=True,
        )

        if booking is None:
            logger.warning("Booking %s not found for admin cancellation", booking_id)
            raise NotFoundError("Booking not found")

        return await self._cancel_booking(
            booking,
            reactivate_service=reactivate_service,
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
            logger.warning("Booking %s not found for status update", booking_id)
            raise NotFoundError("Booking not found")

        allowed = self.ALLOWED_TRANSITIONS[booking.status]

        if new_status not in allowed:
            logger.warning(
                "Status transition rejected for booking %s: %s -> %s",
                booking.id,
                booking.status.value,
                new_status.value,
            )
            raise AppError(
                f"Cannot change booking status from {booking.status.value} to {new_status.value}",
                409,
                "invalid_status_transition",
            )

        # Cancelling through this method must free the service like any other
        # cancellation.
        if new_status == BookingStatus.CANCELLED:
            return await self._cancel_booking(booking)

        previous = booking.status
        updated = await self.repository.update_status(
            booking,
            new_status,
        )
        logger.info(
            "Booking %s status changed %s -> %s",
            updated.id,
            previous.value,
            updated.status.value,
        )
        return updated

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
