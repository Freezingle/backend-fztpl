from uuid import UUID

from app.core.exceptions import DuplicateResourceError, NotFoundError
from app.models.service import Service
from app.repositories.service_repository import ServiceRepository
from app.schemas.service import ServiceCreate, ServiceUpdate


class ServiceService:
    def __init__(self, repository: ServiceRepository) -> None:
        self.repository = repository

    async def create(self, data: ServiceCreate) -> Service:
        services = await self.repository.list(
            search=data.name,
            active_only=False,
            limit=100,
        )

        if any(service.name.lower() == data.name.lower() for service in services):
            raise DuplicateResourceError("A service with this name already exists")

        return await self.repository.create(**data.model_dump())

    async def get(self, service_id: UUID) -> Service:
        service = await self.repository.get_by_id(service_id)

        if service is None:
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
                raise DuplicateResourceError("A service with this name already exists")

        return await self.repository.update(service, update_data)

    async def delete(self, service_id: UUID) -> None:
        service = await self.get(service_id)

        if not service.is_active:
            raise NotFoundError("Service is already inactive")

        await self.repository.update(
            service,
            {"is_active": False},
        )

    async def activate(self, service_id: UUID) -> Service:
        service = await self.get(service_id)

        if service.is_active:
            return service

        return await self.repository.update(
            service,
            {"is_active": True},
        )
