import logging
from uuid import UUID

from app.core.exceptions import AppError, DuplicateResourceError, NotFoundError
from app.models.booking import BookingStatus
from app.models.service import Service
from app.repositories.booking_repository import BookingRepository
from app.repositories.service_repository import ServiceRepository
from app.schemas.service import ServiceCreate, ServiceUpdate
from app.services.booking_service import BookingService

logger = logging.getLogger(__name__)


class ServiceService:
    def __init__(
        self,
        repository: ServiceRepository,
        booking_repository: BookingRepository,
        booking_service: BookingService,
    ) -> None:
        self.repository = repository
        self.booking_repository = booking_repository
        self.booking_service = booking_service

    async def create(self, data: ServiceCreate) -> Service:
        services = await self.repository.list(
            search=data.name,
            active_only=False,
            limit=100,
        )

        if any(service.name.lower() == data.name.lower() for service in services):
            logger.warning("Service creation rejected: name %r already exists", data.name)
            raise DuplicateResourceError("A service with this name already exists")

        service = await self.repository.create(**data.model_dump())
        logger.info("Created service %s (%s)", service.id, service.name)
        return service

    async def get(self, service_id: UUID) -> Service:
        service = await self.repository.get_by_id(service_id)

        if service is None:
            logger.warning("Service %s not found", service_id)
            raise NotFoundError("Service not found")

        return service

    async def list(
        self,
        *,
        offset: int,
        limit: int,
        search: str | None,
        active_only: bool,
    ) -> list[Service]:
        return await self.repository.list(
            offset=offset,
            limit=limit,
            search=search,
            active_only=active_only,
        )

    async def update(
        self,
        service_id: UUID,
        data: ServiceUpdate,
    ) -> Service:
        service = await self.get(service_id)

        if not service.is_active:
            logger.warning("Update rejected: service %s is inactive", service_id)
            raise NotFoundError("Cannot update an inactive service")

        update_data = data.model_dump(exclude_unset=True)

        if "name" in update_data and update_data["name"] is not None:
            services = await self.repository.list(
                search=update_data["name"],
                active_only=False,
                limit=100,
            )

            if any(
                item.id != service_id and item.name.lower() == update_data["name"].lower()
                for item in services
            ):
                logger.warning(
                    "Service update rejected: name %r already exists",
                    update_data["name"],
                )
                raise DuplicateResourceError("A service with this name already exists")

        updated = await self.repository.update(service, update_data)
        logger.info("Updated service %s (%s)", updated.id, updated.name)
        return updated

    async def delete(self, service_id: UUID) -> None:
        """Delete a service.

        - No bookings at all: the service is deleted permanently.
        - Any bookings: the service is deactivated first (so no new bookings can
          be made), pending/confirmed bookings are cancelled, and the row is
          kept as inactive. Bookings reference the service with ON DELETE
          RESTRICT, so the row cannot be removed without destroying booking
          history.
        - Any booking in progress: rejected, because the booking state machine
          does not allow cancelling an in-progress booking.

        All steps must run in a single database transaction.
        """

        service = await self.get(service_id)

        bookings = await self.booking_repository.list_for_service(
            service_id,
            for_update=True,
        )

        # Case 1: nobody ever booked this service -> delete permanently.
        if not bookings:
            await self.repository.delete(service)
            logger.info(
                "Permanently deleted service %s (%s): no bookings",
                service.id,
                service.name,
            )
            return

        # In-progress bookings cannot be cancelled, so refuse to delete.
        if any(b.status == BookingStatus.IN_PROGRESS for b in bookings):
            logger.warning(
                "Delete rejected: service %s has in-progress bookings",
                service_id,
            )
            raise AppError(
                "Service has bookings in progress and cannot be deleted yet",
                409,
                "service_has_active_bookings",
            )

        # Case 2: deactivate first so no new bookings can be created.
        if service.is_active:
            await self.repository.update(service, {"is_active": False})

        # Cancel every booking that is still open.
        open_bookings = [
            b for b in bookings if b.status in (BookingStatus.PENDING, BookingStatus.CONFIRMED)
        ]

        for booking in open_bookings:
            # reactivate_service=False: the service is being removed, so the
            # cancellation must not switch it back on.
            await self.booking_service.admin_cancel_booking(
                booking.id,
                reactivate_service=False,
            )

        logger.info(
            "Deactivated service %s (%s) and cancelled %d booking(s)",
            service.id,
            service.name,
            len(open_bookings),
        )

        # Bookings keep a RESTRICT foreign key to the service, so the row must
        # stay to preserve history. It is inactive, so it cannot be booked.
        logger.info(
            "Service %s kept as inactive: it has booking history",
            service.id,
        )

    async def activate(self, service_id: UUID) -> Service:
        service = await self.get(service_id)

        if service.is_active:
            logger.info("Service %s is already active", service.id)
            return service

        activated = await self.repository.update(
            service,
            {"is_active": True},
        )
        logger.info("Activated service %s (%s)", activated.id, activated.name)
        return activated
