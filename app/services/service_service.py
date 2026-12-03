import logging
from uuid import UUID

from app.core.exceptions import DuplicateResourceError, NotFoundError
from app.models.service import Service
from app.repositories.service_repository import ServiceRepository
from app.schemas.service import ServiceCreate, ServiceUpdate

logger = logging.getLogger(__name__)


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
        service = await self.get(service_id)

        if not service.is_active:
            logger.warning("Delete rejected: service %s is already inactive", service_id)
            raise NotFoundError("Service is already inactive")

        await self.repository.update(
            service,
            {"is_active": False},
        )
        logger.info("Deactivated service %s (%s)", service.id, service.name)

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
