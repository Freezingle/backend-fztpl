"""Unit tests for BookingService against an in-memory repository double."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.core.exceptions import AppError, NotFoundError
from app.models.booking import BookingStatus
from app.models.service import Service
from app.services.booking_service import BookingService
from tests.helpers import future_slot
from tests.unit.fakes import FakeBookingRepository


def build_service() -> tuple[BookingService, FakeBookingRepository]:
    repository = FakeBookingRepository()
    return BookingService(repository), repository


def make_service_row(*, duration_minutes: int = 90) -> Service:
    return Service(
        id=uuid4(),
        name="Deep Tissue Massage",
        description=None,
        price=Decimal("75.00"),
        duration_minutes=duration_minutes,
        is_active=True,
    )


async def test_create_booking_snapshots_service_details() -> None:
    service, repository = build_service()
    bookable = repository.add_service(make_service_row())
    slot = future_slot(minutes=120)

    booking = await service.create_booking(
        customer_id=uuid4(),
        service_id=bookable.id,
        scheduled_at=slot,
        notes="Please use a firm pressure",
    )

    assert booking.service_name == "Deep Tissue Massage"
    assert booking.price == Decimal("75.00")
    assert booking.duration_minutes == 90
    assert booking.status is BookingStatus.PENDING
    assert booking.ends_at == slot + timedelta(minutes=90)
    assert booking.notes == "Please use a firm pressure"


async def test_create_booking_deactivates_the_service() -> None:
    service, repository = build_service()
    bookable = repository.add_service(make_service_row())

    await service.create_booking(uuid4(), bookable.id, future_slot(minutes=120))

    assert bookable.is_active is False
    assert repository.service_active_calls == [(bookable.id, False)]


async def test_create_booking_rejects_an_already_taken_service() -> None:
    service, repository = build_service()
    bookable = repository.add_service(make_service_row())
    await service.create_booking(uuid4(), bookable.id, future_slot(minutes=120))

    with pytest.raises(NotFoundError):
        await service.create_booking(uuid4(), bookable.id, future_slot(minutes=600))


async def test_create_booking_rejects_unknown_service() -> None:
    service, _ = build_service()

    with pytest.raises(NotFoundError):
        await service.create_booking(uuid4(), uuid4(), future_slot())


async def test_create_booking_rejects_inactive_service() -> None:
    service, repository = build_service()
    bookable = repository.add_service(make_service_row())
    repository.forced_active = False

    with pytest.raises(NotFoundError):
        await service.create_booking(uuid4(), bookable.id, future_slot())


async def test_create_booking_rejects_past_slot() -> None:
    service, repository = build_service()
    bookable = repository.add_service(make_service_row())

    with pytest.raises(AppError) as exc_info:
        await service.create_booking(uuid4(), bookable.id, future_slot(minutes=-30))

    assert exc_info.value.status_code == 422
    assert exc_info.value.code == "invalid_booking_time"


async def test_create_booking_rejects_slot_equal_to_now() -> None:
    service, repository = build_service()
    bookable = repository.add_service(make_service_row())

    with pytest.raises(AppError) as exc_info:
        await service.create_booking(uuid4(), bookable.id, datetime.now(UTC))

    assert exc_info.value.code == "invalid_booking_time"


async def test_create_booking_rejects_overlapping_slot() -> None:
    service, repository = build_service()
    bookable = repository.add_service(make_service_row(duration_minutes=60))
    slot = future_slot(minutes=120)
    repository.add_booking(
        service_id=bookable.id,
        scheduled_at=slot,
        ends_at=slot + timedelta(minutes=60),
    )

    with pytest.raises(AppError) as exc_info:
        await service.create_booking(uuid4(), bookable.id, slot + timedelta(minutes=30))

    assert exc_info.value.status_code == 409
    assert exc_info.value.code == "booking_conflict"


async def test_create_booking_allows_adjacent_slot() -> None:
    service, repository = build_service()
    bookable = repository.add_service(make_service_row(duration_minutes=60))
    slot = future_slot(minutes=120)
    repository.add_booking(
        service_id=bookable.id,
        scheduled_at=slot,
        ends_at=slot + timedelta(minutes=60),
    )

    booking = await service.create_booking(uuid4(), bookable.id, slot + timedelta(minutes=60))

    assert booking.scheduled_at == slot + timedelta(minutes=60)


async def test_create_booking_ignores_cancelled_overlap() -> None:
    service, repository = build_service()
    bookable = repository.add_service(make_service_row(duration_minutes=60))
    slot = future_slot(minutes=120)
    repository.add_booking(
        service_id=bookable.id,
        scheduled_at=slot,
        ends_at=slot + timedelta(minutes=60),
        status=BookingStatus.CANCELLED,
    )

    booking = await service.create_booking(uuid4(), bookable.id, slot)

    assert booking.status is BookingStatus.PENDING


async def test_cancel_pending_booking_succeeds() -> None:
    service, repository = build_service()
    booking = repository.add_booking(status=BookingStatus.PENDING)

    cancelled = await service.cancel_booking(booking.id, booking.customer_id)

    assert cancelled.status is BookingStatus.CANCELLED
    assert repository.last_get_by_id_kwargs["for_update"] is True
    assert repository.last_get_by_id_kwargs["customer_id"] == booking.customer_id


async def test_cancel_confirmed_booking_succeeds() -> None:
    service, repository = build_service()
    booking = repository.add_booking(status=BookingStatus.CONFIRMED)

    cancelled = await service.cancel_booking(booking.id, booking.customer_id)

    assert cancelled.status is BookingStatus.CANCELLED


async def test_cancel_booking_makes_the_service_bookable_again() -> None:
    service, repository = build_service()
    bookable = repository.add_service(make_service_row())
    booking = await service.create_booking(uuid4(), bookable.id, future_slot(minutes=120))

    await service.cancel_booking(booking.id, booking.customer_id)

    assert bookable.is_active is True
    assert repository.service_active_calls == [
        (bookable.id, False),
        (bookable.id, True),
    ]


async def test_admin_cancel_can_keep_the_service_inactive() -> None:
    service, repository = build_service()
    bookable = repository.add_service(make_service_row())
    booking = await service.create_booking(uuid4(), bookable.id, future_slot(minutes=120))

    cancelled = await service.admin_cancel_booking(
        booking.id,
        reactivate_service=False,
    )

    assert cancelled.status is BookingStatus.CANCELLED
    assert bookable.is_active is False
    assert repository.service_active_calls == [(bookable.id, False)]


async def test_cancelling_through_a_status_update_frees_the_service() -> None:
    service, repository = build_service()
    bookable = repository.add_service(make_service_row())
    booking = await service.create_booking(uuid4(), bookable.id, future_slot(minutes=120))

    updated = await service.update_booking_status(booking.id, BookingStatus.CANCELLED)

    assert updated.status is BookingStatus.CANCELLED
    assert bookable.is_active is True


async def test_cancel_completed_booking_is_rejected() -> None:
    service, repository = build_service()
    booking = repository.add_booking(status=BookingStatus.COMPLETED)

    with pytest.raises(AppError) as exc_info:
        await service.cancel_booking(booking.id, booking.customer_id)

    assert exc_info.value.status_code == 409
    assert exc_info.value.code == "invalid_status_transition"


async def test_cancel_already_cancelled_booking_is_rejected() -> None:
    service, repository = build_service()
    booking = repository.add_booking(status=BookingStatus.CANCELLED)

    with pytest.raises(AppError) as exc_info:
        await service.cancel_booking(booking.id, booking.customer_id)

    assert exc_info.value.code == "invalid_status_transition"


async def test_cancel_in_progress_booking_is_rejected() -> None:
    service, repository = build_service()
    booking = repository.add_booking(status=BookingStatus.IN_PROGRESS)

    with pytest.raises(AppError):
        await service.cancel_booking(booking.id, booking.customer_id)


async def test_cancel_booking_of_another_customer_is_not_found() -> None:
    service, repository = build_service()
    booking = repository.add_booking()

    with pytest.raises(NotFoundError):
        await service.cancel_booking(booking.id, uuid4())


async def test_cancel_missing_booking_is_not_found() -> None:
    service, _ = build_service()

    with pytest.raises(NotFoundError):
        await service.cancel_booking(uuid4(), uuid4())


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (BookingStatus.PENDING, BookingStatus.CONFIRMED),
        (BookingStatus.PENDING, BookingStatus.CANCELLED),
        (BookingStatus.CONFIRMED, BookingStatus.IN_PROGRESS),
        (BookingStatus.CONFIRMED, BookingStatus.CANCELLED),
        (BookingStatus.IN_PROGRESS, BookingStatus.COMPLETED),
    ],
)
async def test_allowed_status_transitions(current: BookingStatus, target: BookingStatus) -> None:
    service, repository = build_service()
    booking = repository.add_booking(status=current)

    updated = await service.update_booking_status(booking.id, target)

    assert updated.status is target


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (BookingStatus.PENDING, BookingStatus.IN_PROGRESS),
        (BookingStatus.PENDING, BookingStatus.COMPLETED),
        (BookingStatus.CONFIRMED, BookingStatus.COMPLETED),
        (BookingStatus.CONFIRMED, BookingStatus.PENDING),
        (BookingStatus.IN_PROGRESS, BookingStatus.CONFIRMED),
        (BookingStatus.COMPLETED, BookingStatus.CANCELLED),
        (BookingStatus.CANCELLED, BookingStatus.CONFIRMED),
        (BookingStatus.CANCELLED, BookingStatus.PENDING),
    ],
)
async def test_rejected_status_transitions(current: BookingStatus, target: BookingStatus) -> None:
    service, repository = build_service()
    booking = repository.add_booking(status=current)

    with pytest.raises(AppError) as exc_info:
        await service.update_booking_status(booking.id, target)

    assert exc_info.value.status_code == 409
    assert exc_info.value.code == "invalid_status_transition"
    assert booking.status is current


async def test_update_status_missing_booking_is_not_found() -> None:
    service, _ = build_service()

    with pytest.raises(NotFoundError):
        await service.update_booking_status(uuid4(), BookingStatus.CONFIRMED)


async def test_customer_bookings_are_scoped_to_customer() -> None:
    service, repository = build_service()
    customer_id = uuid4()
    repository.add_booking(customer_id=customer_id)
    repository.add_booking(customer_id=uuid4())

    rows = await service.get_customer_bookings(customer_id)

    assert len(rows) == 1
    assert rows[0].customer_id == customer_id


async def test_customer_bookings_filter_by_status() -> None:
    service, repository = build_service()
    customer_id = uuid4()
    repository.add_booking(customer_id=customer_id, status=BookingStatus.PENDING)
    repository.add_booking(customer_id=customer_id, status=BookingStatus.CONFIRMED)

    rows = await service.get_customer_bookings(customer_id, status=BookingStatus.CONFIRMED)

    assert [booking.status for booking in rows] == [BookingStatus.CONFIRMED]


async def test_all_bookings_filter_by_status_and_service() -> None:
    service, repository = build_service()
    service_id = uuid4()
    repository.add_booking(service_id=service_id, status=BookingStatus.PENDING)
    repository.add_booking(service_id=service_id, status=BookingStatus.CONFIRMED)
    repository.add_booking(service_id=uuid4(), status=BookingStatus.PENDING)

    rows = await service.get_all_bookings(status=BookingStatus.PENDING, service_id=service_id)

    assert len(rows) == 1
    assert rows[0].service_id == service_id
