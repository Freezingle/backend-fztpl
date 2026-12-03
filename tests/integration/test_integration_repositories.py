"""Integration tests for the repositories against a real (SQLite) database."""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.booking import BookingStatus
from app.repositories.booking_repository import BookingRepository
from app.repositories.service_repository import ServiceRepository
from app.repositories.user_repository import UserRepository
from tests.helpers import future_slot


async def test_user_repository_normalises_email(db_session: AsyncSession) -> None:
    repository = UserRepository(db_session)

    user = await repository.create(
        email="Mixed.Case@Example.COM",
        hashed_password="hashed",
        full_name="Mixed Case",
    )

    assert user.email == "mixed.case@example.com"


async def test_user_repository_lookup_is_case_insensitive(db_session: AsyncSession) -> None:
    repository = UserRepository(db_session)
    await repository.create(
        email="user@example.com",
        hashed_password="hashed",
        full_name=None,
    )

    found = await repository.get_by_email("USER@Example.com")

    assert found is not None
    assert found.email == "user@example.com"


async def test_user_repository_get_by_id(db_session: AsyncSession, make_user) -> None:
    repository = UserRepository(db_session)
    user = await make_user(email="by-id@example.com")

    assert (await repository.get_by_id(user.id)) is user
    assert await repository.get_by_id(user.id) is not None


async def test_user_repository_returns_none_for_missing_rows(db_session: AsyncSession) -> None:
    repository = UserRepository(db_session)
    from uuid import uuid4

    assert await repository.get_by_email("nobody@example.com") is None
    assert await repository.get_by_id(uuid4()) is None


async def test_service_repository_creates_and_reads(db_session: AsyncSession) -> None:
    repository = ServiceRepository(db_session)

    created = await repository.create(
        name="Deep Tissue Massage",
        description="Firm pressure",
        price=Decimal("75.00"),
        duration_minutes=60,
    )

    assert await repository.get_by_id(created.id) is not None
    assert created.is_active is True


async def test_service_repository_filters_active_and_search(db_session: AsyncSession) -> None:
    repository = ServiceRepository(db_session)
    await repository.create(name="Deep Tissue Massage", price=1, duration_minutes=30)
    await repository.create(name="Swedish Massage", price=1, duration_minutes=30)
    await repository.create(name="Hidden Massage", price=1, duration_minutes=30, is_active=False)

    active = await repository.list(active_only=True)
    everything = await repository.list(active_only=False)
    searched = await repository.list(search="swedish", active_only=False)

    assert {service.name for service in active} == {"Deep Tissue Massage", "Swedish Massage"}
    assert len(everything) == 3
    assert [service.name for service in searched] == ["Swedish Massage"]


async def test_service_repository_paginates(db_session: AsyncSession) -> None:
    repository = ServiceRepository(db_session)
    for index in range(5):
        await repository.create(name=f"Service {index}", price=1, duration_minutes=30)

    page = await repository.list(offset=1, limit=2)

    assert len(page) == 2


async def test_service_repository_updates_and_deletes(db_session: AsyncSession) -> None:
    repository = ServiceRepository(db_session)
    service = await repository.create(name="Original", price=10, duration_minutes=30)

    updated = await repository.update(service, {"name": "Updated", "price": Decimal("20.00")})
    assert updated.name == "Updated"
    assert updated.price == Decimal("20.00")

    await repository.delete(updated)
    assert await repository.get_by_id(service.id) is None


async def test_booking_repository_finds_overlaps(db_session: AsyncSession) -> None:
    repository = BookingRepository(db_session)
    from tests.helpers import create_booking, create_service, create_user

    customer = await create_user(db_session, email="overlap@example.com")
    service = await create_service(db_session, duration_minutes=60)
    start = future_slot(minutes=100)
    await create_booking(
        db_session,
        customer=customer,
        service=service,
        scheduled_at=start,
    )

    assert await repository.has_overlap(
        service.id, start + timedelta(minutes=30), start + timedelta(minutes=90)
    )
    assert not await repository.has_overlap(
        service.id, start + timedelta(minutes=60), start + timedelta(minutes=120)
    )
    assert not await repository.has_overlap(service.id, start - timedelta(minutes=60), start)


async def test_booking_repository_ignores_cancelled_overlaps(db_session: AsyncSession) -> None:
    repository = BookingRepository(db_session)
    from tests.helpers import create_booking, create_service, create_user

    customer = await create_user(db_session, email="cancelled@example.com")
    service = await create_service(db_session, duration_minutes=60)
    start = future_slot(minutes=100)
    await create_booking(
        db_session,
        customer=customer,
        service=service,
        scheduled_at=start,
        status=BookingStatus.CANCELLED,
    )

    assert not await repository.has_overlap(service.id, start, start + timedelta(minutes=60))


async def test_booking_repository_scopes_lookups_by_customer(
    db_session: AsyncSession, make_user, make_service, make_booking
) -> None:
    repository = BookingRepository(db_session)
    owner = await make_user(email="owner@example.com")
    stranger = await make_user(email="stranger@example.com")
    service = await make_service()
    booking = await make_booking(customer=owner, service=service)

    assert await repository.get_by_id(booking.id, customer_id=owner.id) is not None
    assert await repository.get_by_id(booking.id, customer_id=stranger.id) is None


async def test_booking_repository_lists_by_customer_and_status(
    db_session: AsyncSession, make_user, make_service, make_booking
) -> None:
    repository = BookingRepository(db_session)
    customer = await make_user(email="lister@example.com")
    service = await make_service()
    pending = await make_booking(customer=customer, service=service, status=BookingStatus.PENDING)
    await make_booking(customer=customer, service=service, status=BookingStatus.CONFIRMED)

    rows = await repository.list_for_customer(customer.id, 0, 20, BookingStatus.PENDING)

    assert [row.id for row in rows] == [pending.id]


async def test_booking_repository_lists_all_with_filters(
    db_session: AsyncSession, make_user, make_service, make_booking
) -> None:
    repository = BookingRepository(db_session)
    customer = await make_user(email="admin-filter@example.com")
    service = await make_service()
    other_service = await make_service(name="Other Service")
    expected = await make_booking(
        customer=customer, service=service, status=BookingStatus.CONFIRMED
    )
    await make_booking(customer=customer, service=other_service, status=BookingStatus.CONFIRMED)

    rows = await repository.list_all(0, 20, BookingStatus.CONFIRMED, service.id)

    assert [row.id for row in rows] == [expected.id]


async def test_booking_repository_lists_bookings_for_a_service(
    db_session: AsyncSession, make_user, make_service, make_booking
) -> None:
    repository = BookingRepository(db_session)
    customer = await make_user(email="service-list@example.com")
    service = await make_service()
    other_service = await make_service(name="Other Service")
    expected = await make_booking(customer=customer, service=service)
    await make_booking(customer=customer, service=other_service)

    rows = await repository.list_for_service(service.id)

    assert [row.id for row in rows] == [expected.id]
    assert await repository.list_for_service(service.id, for_update=True) != []


async def test_booking_repository_toggles_the_service_active_flag(
    db_session: AsyncSession, make_service
) -> None:
    from sqlalchemy import select

    from app.models.service import Service

    repository = BookingRepository(db_session)
    service = await make_service()

    def active_flag() -> object:
        return select(Service.is_active).where(Service.id == service.id)

    await repository.set_service_active(service.id, False)
    assert await db_session.scalar(active_flag()) is False

    await repository.set_service_active(service.id, True)
    assert await db_session.scalar(active_flag()) is True


async def test_booking_repository_returns_active_service_only(
    db_session: AsyncSession, make_service
) -> None:
    repository = BookingRepository(db_session)
    active = await make_service(name="Active")
    inactive = await make_service(name="Inactive", is_active=False)

    assert await repository.lock_active_service(active.id) is not None
    assert await repository.lock_active_service(inactive.id) is None
