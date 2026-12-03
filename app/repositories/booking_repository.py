from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.booking import Booking, BookingStatus
from app.models.service import Service

BLOCKING_STATUSES = [
    BookingStatus.PENDING,
    BookingStatus.CONFIRMED,
    BookingStatus.IN_PROGRESS,
]


class BookingRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def lock_active_service(self, service_id: UUID) -> Service | None:
        result = await self.session.execute(
            select(Service)
            .where(
                Service.id == service_id,
                Service.is_active.is_(True),
            )
            .with_for_update()
        )
        return result.scalar_one_or_none()

    async def has_overlap(
        self,
        service_id: UUID,
        scheduled_at,
        ends_at,
    ) -> bool:
        result = await self.session.execute(
            select(Booking.id)
            .where(
                Booking.service_id == service_id,
                Booking.status.in_(BLOCKING_STATUSES),
                Booking.scheduled_at < ends_at,
                Booking.ends_at > scheduled_at,
            )
            .limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def create(self, **data) -> Booking:
        booking = Booking(**data)
        self.session.add(booking)
        await self.session.flush()
        await self.session.refresh(booking)
        return booking

    async def get_by_id(
        self,
        booking_id: UUID,
        customer_id: UUID | None = None,
        for_update: bool = False,
    ) -> Booking | None:
        query = select(Booking).where(Booking.id == booking_id)

        if customer_id is not None:
            query = query.where(Booking.customer_id == customer_id)

        if for_update:
            query = query.with_for_update()

        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def list_for_customer(
        self,
        customer_id: UUID,
        offset: int,
        limit: int,
        status: BookingStatus | None = None,
    ) -> list[Booking]:
        query = select(Booking).where(Booking.customer_id == customer_id)

        if status is not None:
            query = query.where(Booking.status == status)

        query = query.order_by(Booking.scheduled_at.desc()).offset(offset).limit(limit)

        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def list_all(
        self,
        offset: int,
        limit: int,
        status: BookingStatus | None = None,
        service_id: UUID | None = None,
    ) -> list[Booking]:
        query = select(Booking)

        if status is not None:
            query = query.where(Booking.status == status)

        if service_id is not None:
            query = query.where(Booking.service_id == service_id)

        query = query.order_by(Booking.scheduled_at.desc()).offset(offset).limit(limit)

        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def list_for_service(
        self,
        service_id: UUID,
        *,
        for_update: bool = False,
    ) -> list[Booking]:
        query = select(Booking).where(Booking.service_id == service_id)

        if for_update:
            query = query.with_for_update()

        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def set_service_active(self, service_id: UUID, is_active: bool) -> None:
        """Flip the bookable flag of a service as part of a booking lifecycle."""
        await self.session.execute(
            update(Service).where(Service.id == service_id).values(is_active=is_active)
        )

    async def update_status(self, booking: Booking, status: BookingStatus) -> Booking:
        booking.status = status
        await self.session.flush()
        await self.session.refresh(booking)
        return booking
