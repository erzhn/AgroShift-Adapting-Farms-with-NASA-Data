"""Farm CRUD is owned by modules.farms; remaining full-product assets are separate."""

from uuid import UUID

from app.core.errors import NotImplementedYetError
from app.modules.farms import schemas, service
from app.modules.farms.router import DB, router


@router.get("/farms/{farm_id}/orchards", summary="Сады", response_model=list[schemas.Orchard])
def list_orchards(farm_id: UUID, db: DB):
    return service.get_farm(farm_id, session=db).orchards


@router.get("/farms/{farm_id}/herds", summary="Животные", response_model=list[schemas.Herd])
def list_herds(farm_id: UUID, db: DB):
    return service.get_farm(farm_id, session=db).herds


@router.get(
    "/farms/{farm_id}/equipment", summary="Техника", response_model=list[schemas.Equipment]
)
def list_equipment(farm_id: UUID, db: DB):
    return service.list_equipment(farm_id, session=db)


@router.get(
    "/farms/{farm_id}/obligations", summary="Обязательства",
    response_model=list[schemas.Obligation],
)
def list_obligations(farm_id: UUID, db: DB):
    return service.list_obligations(farm_id, session=db)


@router.post("/farms/{farm_id}/events", summary="Факт: полив, расход, уборка, продажа")
def farms_11() -> None:
    raise NotImplementedYetError("Факт: полив, расход, уборка, продажа", "UC-8")


@router.get("/farms/{farm_id}/plan-fact", summary="План-факт за сезон")
def farms_12() -> None:
    raise NotImplementedYetError("План-факт за сезон", "М16")
