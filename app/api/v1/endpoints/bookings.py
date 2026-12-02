from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_booking_service,
    get_current_admin,
    get_current_user,
)
from app.db.session import get_db_session
from app.models.booking import BookingStatus
from app.models.user import User
from app.schemas.booking import (
    BookingCreate,
    BookingRead,
    BookingStatusUpdate,
)
from app.services.booking_service import BookingService

router = APIRouter()


@router.post("/", response_model=BookingRead, status_code=status.HTTP_201_CREATED)
async def create_booking(
    data: BookingCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[BookingService, Depends(get_booking_service)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
):
    booking = await service.create_booking(
        customer_id=current_user.id,
        service_id=data.service_id,
        scheduled_at=data.scheduled_at,
        notes=data.notes,
    )
    await session.commit()
    return booking


@router.get("/me", response_model=list[BookingRead])
async def get_my_bookings(
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[BookingService, Depends(get_booking_service)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    booking_status: Annotated[BookingStatus | None, Query(alias="status")] = None,
):
    return await service.get_customer_bookings(current_user.id, offset, limit, booking_status)


@router.post("/{booking_id}/cancel", response_model=BookingRead)
async def cancel_booking(
    booking_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[BookingService, Depends(get_booking_service)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
):
    booking = await service.cancel_booking(booking_id, current_user.id)
    await session.commit()
    return booking


@router.get("/", response_model=list[BookingRead])
async def get_all_bookings(
    current_user: Annotated[User, Depends(get_current_admin)],
    service: Annotated[BookingService, Depends(get_booking_service)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    booking_status: Annotated[BookingStatus | None, Query(alias="status")] = None,
    service_id: UUID | None = None,
):
    return await service.get_all_bookings(offset, limit, booking_status, service_id)


@router.patch("/{booking_id}/status", response_model=BookingRead)
async def update_booking_status(
    booking_id: UUID,
    data: BookingStatusUpdate,
    current_user: Annotated[User, Depends(get_current_admin)],
    service: Annotated[BookingService, Depends(get_booking_service)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
):
    booking = await service.update_booking_status(booking_id, data.status)
    await session.commit()
    return booking
