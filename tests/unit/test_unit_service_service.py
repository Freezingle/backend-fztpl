"""Unit tests for ServiceService against an in-memory repository double."""

from decimal import Decimal
from uuid import uuid4

import pytest

from app.core.exceptions import AppError, DuplicateResourceError, NotFoundError
from app.models.booking import BookingStatus
from app.schemas.service import ServiceCreate, ServiceUpdate
from app.services.booking_service import BookingService
from app.services.service_service import ServiceService
from tests.unit.fakes import FakeBookingRepository, FakeServiceRepository


def build_with_bookings() -> tuple[ServiceService, FakeServiceRepository, FakeBookingRepository]:
    repository = FakeServiceRepository()
    booking_repository = FakeBookingRepository()
    booking_service = BookingService(booking_repository)
    return (
        ServiceService(repository, booking_repository, booking_service),
        repository,
        booking_repository,
    )


def build_service() -> tuple[ServiceService, FakeServiceRepository]:
    service, repository, _ = build_with_bookings()
    return service, repository


def make_create(name: str = "Deep Tissue Massage") -> ServiceCreate:
    return ServiceCreate(
        name=name,
        description="A relaxing session",
        price=Decimal("75.00"),
        duration_minutes=60,
    )


async def test_create_service_persists_all_fields() -> None:
    service, repository = build_service()

    created = await service.create(make_create())

    assert created.name == "Deep Tissue Massage"
    assert created.price == Decimal("75.00")
    assert created.duration_minutes == 60
    assert repository.last_list_kwargs["active_only"] is False


async def test_create_service_rejects_case_insensitive_duplicate() -> None:
    service, _ = build_service()
    await service.create(make_create("Deep Tissue Massage"))

    with pytest.raises(DuplicateResourceError):
        await service.create(make_create("deep tissue massage"))


async def test_create_service_allows_similar_but_distinct_names() -> None:
    service, _ = build_service()
    await service.create(make_create("Deep Tissue Massage"))

    created = await service.create(make_create("Swedish Massage"))

    assert created.name == "Swedish Massage"


async def test_get_service_raises_when_missing() -> None:
    service, _ = build_service()

    with pytest.raises(NotFoundError):
        await service.get(uuid4())


async def test_get_service_returns_existing_service() -> None:
    service, repository = build_service()
    existing = repository.add()

    assert await service.get(existing.id) is existing


async def test_list_forwards_pagination_and_filters() -> None:
    service, repository = build_service()
    repository.add(name="Deep Tissue Massage")
    repository.add(name="Swedish Massage")
    repository.add(name="Hot Stone", is_active=False)

    rows = await service.list(offset=0, limit=1, search="massage", active_only=True)

    assert len(rows) == 1
    assert repository.last_list_kwargs == {
        "offset": 0,
        "limit": 1,
        "search": "massage",
        "active_only": True,
    }


async def test_update_applies_partial_changes() -> None:
    service, repository = build_service()
    existing = repository.add()

    updated = await service.update(existing.id, ServiceUpdate(price=Decimal("99.50")))

    assert updated.price == Decimal("99.50")
    assert updated.name == "Deep Tissue Massage"


async def test_update_can_deactivate_service() -> None:
    service, repository = build_service()
    existing = repository.add()

    updated = await service.update(existing.id, ServiceUpdate(is_active=False))

    assert updated.is_active is False


async def test_update_rejects_renaming_to_another_services_name() -> None:
    service, repository = build_service()
    repository.add(name="Deep Tissue Massage")
    other = repository.add(name="Swedish Massage")

    with pytest.raises(DuplicateResourceError):
        await service.update(other.id, ServiceUpdate(name="deep tissue massage"))


async def test_update_allows_keeping_its_own_name() -> None:
    service, repository = build_service()
    existing = repository.add(name="Deep Tissue Massage")

    updated = await service.update(existing.id, ServiceUpdate(name="Deep Tissue Massage"))

    assert updated.name == "Deep Tissue Massage"


async def test_update_ignores_unset_fields() -> None:
    service, repository = build_service()
    existing = repository.add(description="Original")

    updated = await service.update(existing.id, ServiceUpdate())

    assert updated.description == "Original"


async def test_update_missing_service_raises_not_found() -> None:
    service, _ = build_service()

    with pytest.raises(NotFoundError):
        await service.update(uuid4(), ServiceUpdate(name="Any"))


async def test_delete_removes_a_service_without_bookings() -> None:
    service, repository, _ = build_with_bookings()
    existing = repository.add()

    await service.delete(existing.id)

    assert repository.services == []
    assert repository.deleted == [existing]


async def test_delete_deactivates_and_cancels_open_bookings() -> None:
    service, repository, bookings = build_with_bookings()
    existing = repository.add()
    pending = bookings.add_booking(service_id=existing.id, status=BookingStatus.PENDING)
    confirmed = bookings.add_booking(service_id=existing.id, status=BookingStatus.CONFIRMED)

    await service.delete(existing.id)

    assert pending.status is BookingStatus.CANCELLED
    assert confirmed.status is BookingStatus.CANCELLED
    assert existing.is_active is False
    assert repository.deleted == []


async def test_delete_keeps_a_service_that_has_cancelled_history() -> None:
    service, repository, bookings = build_with_bookings()
    existing = repository.add()
    bookings.add_booking(service_id=existing.id, status=BookingStatus.CANCELLED)

    await service.delete(existing.id)

    assert existing.is_active is False
    assert repository.deleted == []
    assert repository.services == [existing]


async def test_delete_keeps_completed_history_as_an_inactive_service() -> None:
    service, repository, bookings = build_with_bookings()
    existing = repository.add()
    bookings.add_booking(service_id=existing.id, status=BookingStatus.COMPLETED)
    open_booking = bookings.add_booking(service_id=existing.id, status=BookingStatus.PENDING)

    await service.delete(existing.id)

    assert existing.is_active is False
    assert open_booking.status is BookingStatus.CANCELLED
    assert repository.deleted == []
    assert repository.services == [existing]


async def test_delete_rejects_a_service_with_bookings_in_progress() -> None:
    service, repository, bookings = build_with_bookings()
    existing = repository.add()
    bookings.add_booking(service_id=existing.id, status=BookingStatus.IN_PROGRESS)

    with pytest.raises(AppError) as exc_info:
        await service.delete(existing.id)

    assert exc_info.value.status_code == 409
    assert exc_info.value.code == "service_has_active_bookings"
    assert existing.is_active is True
    assert repository.deleted == []


async def test_delete_ignores_bookings_of_other_services() -> None:
    service, repository, bookings = build_with_bookings()
    existing = repository.add()
    bookings.add_booking(status=BookingStatus.IN_PROGRESS)

    await service.delete(existing.id)

    assert repository.deleted == [existing]


async def test_delete_missing_service_raises_not_found() -> None:
    service, _ = build_service()

    with pytest.raises(NotFoundError):
        await service.delete(uuid4())
