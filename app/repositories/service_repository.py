
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.service import Service


class ServiceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, service_id: UUID) -> Service | None:
        result = await self.session.execute(
            select(Service).where(Service.id == service_id)
        )
        return result.scalar_one_or_none()

    async def list(
        self,
        *,
        offset: int = 0,
        limit: int = 20,
        search: str | None = None,
        active_only: bool = True,
    ) -> list[Service]:
        query = select(Service)

        if active_only:
            query = query.where(Service.is_active.is_(True))

        if search:
            query = query.where(Service.name.ilike(f"%{search}%"))

        query = query.order_by(Service.created_at.desc())
        query = query.offset(offset).limit(limit)

        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def create(self, **data) -> Service:
        service = Service(**data)
        self.session.add(service)
        await self.session.flush()
        await self.session.refresh(service)
        return service

    async def update(self, service: Service, data: dict) -> Service:
        for key, value in data.items():
            setattr(service, key, value)

        await self.session.flush()
        await self.session.refresh(service)
        return service

    async def delete(self, service: Service) -> None:
        await self.session.delete(service)
        await self.session.flush()
