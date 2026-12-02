from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_current_admin,
    get_service_service,
)
from app.db.session import get_db_session
from app.models.user import User
from app.schemas.service import ServiceCreate, ServiceRead, ServiceUpdate
from app.services.service_service import ServiceService

router = APIRouter()


@router.post(
    "/",
    response_model=ServiceRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_service(
    data: ServiceCreate,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    service_service: Annotated[ServiceService, Depends(get_service_service)],
    _: Annotated[User, Depends(get_current_admin)],
):
    service = await service_service.create(data)
    await session.commit()
    return service


@router.get("/", response_model=list[ServiceRead])
async def list_services(
    service_service: Annotated[ServiceService, Depends(get_service_service)],
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, max_length=150),
):
    return await service_service.list(
        offset=offset,
        limit=limit,
        search=search,
        active_only=True,
    )


@router.get("/{service_id}", response_model=ServiceRead)
async def get_service(
    service_id: UUID,
    service_service: Annotated[ServiceService, Depends(get_service_service)],
):
    service = await service_service.get(service_id)

    if not service.is_active:
        from app.core.exceptions import NotFoundError

        raise NotFoundError("Service not found")

    return service


@router.patch(
    "/{service_id}",
    response_model=ServiceRead,
)
async def update_service(
    service_id: UUID,
    data: ServiceUpdate,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    service_service: Annotated[ServiceService, Depends(get_service_service)],
    _: Annotated[User, Depends(get_current_admin)],
):
    service = await service_service.update(service_id, data)
    await session.commit()
    return service


@router.delete(
    "/{service_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_service(
    service_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    service_service: Annotated[ServiceService, Depends(get_service_service)],
    _: Annotated[User, Depends(get_current_admin)],
):
    await service_service.delete(service_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
