"""Read contracts for other modules; no HTTP calls and no implicit seed fallback.

Call get_farm(farm_id) or get_crop(crop_id) directly. An optional keyword-only
session lets a caller read within its own transaction; this service never commits.
"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import models
from app.core.errors import NotFoundError
from app.modules.farms import schemas


@contextmanager
def _session(existing: Session | None) -> Iterator[Session]:
    if existing is not None:
        yield existing
    else:
        from app.db.session import SessionLocal

        with SessionLocal() as owned:
            yield owned


def _id(value: UUID | str, entity: str) -> UUID:
    try:
        return value if isinstance(value, UUID) else UUID(value)
    except (ValueError, TypeError, AttributeError) as exc:
        raise NotFoundError(entity, value) from exc


def _data(row: object, schema: type[schemas.Contract], *exclude: str) -> dict:
    return {name: getattr(row, name) for name in schema.model_fields if name not in exclude}


def list_crops(*, session: Session | None = None) -> list[schemas.Crop]:
    with _session(session) as db:
        return _crops(db)


def get_farm(farm_id: UUID | str, *, session: Session | None = None) -> schemas.Farm:
    farms = get_farms([_id(farm_id, "Farm")], session=session)
    if not farms:
        raise NotFoundError("Farm", farm_id)
    return farms[0]


def get_farms(farm_ids: list[UUID], *, session: Session | None = None) -> list[schemas.Farm]:
    """Farms ordered by id; the number of queries does not depend on how many are read."""
    with _session(session) as db:
        farms = db.scalars(
            select(models.Farm)
            .where(models.Farm.id.in_(farm_ids))
            .order_by(models.Farm.id)
            .options(
                selectinload(models.Farm.fields).selectinload(models.Field.seasons),
                selectinload(models.Farm.orchards),
                selectinload(models.Farm.herds),
                selectinload(models.Farm.cash_accounts),
            )
        ).all()
        variant_ids = {
            s.crop_variant_id for farm in farms for field in farm.fields for s in field.seasons
        }
        crops = dict(
            db.execute(
                select(models.CropVariant.id, models.CropVariant.crop_id).where(
                    models.CropVariant.id.in_(variant_ids)
                )
            ).all()
        ) if variant_ids else {}
        rights: dict[UUID, list[models.WaterRight]] = {}
        for right in db.scalars(
            select(models.WaterRight)
            .where(models.WaterRight.farm_id.in_([farm.id for farm in farms]))
            .order_by(models.WaterRight.season, models.WaterRight.id)
        ):
            rights.setdefault(right.farm_id, []).append(right)
        return [_farm(farm, crops, rights.get(farm.id, [])) for farm in farms]


def _farm(farm: models.Farm, crops: dict, rights: list[models.WaterRight]) -> schemas.Farm:
    fields = []
    for field in sorted(farm.fields, key=lambda item: str(item.id)):
        values = _data(field, schemas.Field, "geometry", "location", "seasons")
        values.update(
            geometry=json.loads(field.geometry_geojson) if field.geometry_geojson else None,
            location=json.loads(field.location_geojson) if field.location_geojson else None,
            seasons=[
                schemas.CropSeason(
                    **_data(season, schemas.CropSeason, "crop_id"),
                    crop_id=crops[season.crop_variant_id],
                )
                for season in sorted(field.seasons, key=lambda s: (s.year, str(s.id)))
            ],
        )
        fields.append(schemas.Field(**values))
    return schemas.Farm(
        **_data(farm, schemas.Farm, "fields", "orchards", "herds", "cash_accounts", "water_rights"),
        fields=fields,
        orchards=[
            schemas.Orchard.model_validate(x)
            for x in sorted(farm.orchards, key=lambda x: str(x.id))
        ],
        herds=[schemas.Herd.model_validate(x) for x in sorted(farm.herds, key=lambda x: str(x.id))],
        cash_accounts=[
            schemas.CashAccount.model_validate(x)
            for x in sorted(farm.cash_accounts, key=lambda x: str(x.id))
        ],
        water_rights=[schemas.WaterRight.model_validate(x) for x in rights],
    )


def get_crop(crop_id: UUID | str, *, session: Session | None = None) -> schemas.Crop:
    """Return agronomy, variants, monthly costs, and the latest regional price in som/t.

    Farm-specific prices and other units are deliberately not mixed into this
    shared Chuy catalog. Missing prices remain None and mark completeness partial.
    """
    with _session(session) as db:
        crops = _crops(db, _id(crop_id, "Crop"))
        if not crops:
            raise NotFoundError("Crop", crop_id)
        return crops[0]


def _crops(db: Session, crop_id: UUID | None = None) -> list[schemas.Crop]:
    statement = (
        select(models.Crop).options(selectinload(models.Crop.variants)).order_by(models.Crop.code)
    )
    if crop_id is not None:
        statement = statement.where(models.Crop.id == crop_id)
    crops = db.scalars(statement).all()
    if not crops:
        return []
    norms: dict[UUID, list[schemas.CostNorm]] = {}
    for norm in db.scalars(
        select(models.CostNorm)
        .where(models.CostNorm.crop_variant_id.in_([v.id for c in crops for v in c.variants]))
        .order_by(models.CostNorm.month, models.CostNorm.operation, models.CostNorm.id)
    ):
        norms.setdefault(norm.crop_variant_id, []).append(schemas.CostNorm.model_validate(norm))
    prices: dict[str, schemas.Price] = {}
    for price in db.scalars(
        select(models.PriceItem)
        .where(
            models.PriceItem.item_kind == "crop",
            models.PriceItem.item_code.in_([crop.code for crop in crops]),
            models.PriceItem.region == "chuy",
            models.PriceItem.unit == "t",
            models.PriceItem.farm_id.is_(None),
        )
        .distinct(models.PriceItem.item_code)  # the latest price of every crop
        .order_by(models.PriceItem.item_code, models.PriceItem.date.desc(), models.PriceItem.id)
    ):
        prices[price.item_code] = schemas.Price.model_validate(price)
    return [
        schemas.Crop(
            **_data(crop, schemas.Crop, "variants", "price"),
            price=prices.get(crop.code),
            variants=[
                schemas.CropVariant(
                    **_data(variant, schemas.CropVariant, "costs"), costs=norms.get(variant.id, [])
                )
                for variant in sorted(crop.variants, key=lambda item: item.code)
            ],
        )
        for crop in crops
    ]


def list_equipment(farm_id: UUID, *, session: Session | None = None) -> list[schemas.Equipment]:
    return _farm_rows(farm_id, models.Equipment, schemas.Equipment, session)


def list_obligations(farm_id: UUID, *, session: Session | None = None) -> list[schemas.Obligation]:
    return _farm_rows(farm_id, models.Obligation, schemas.Obligation, session)


def _farm_rows(farm_id: UUID, model, schema, session: Session | None) -> list:
    with _session(session) as db:
        if db.get(models.Farm, farm_id) is None:
            raise NotFoundError("Farm", farm_id)
        rows = db.scalars(select(model).where(model.farm_id == farm_id).order_by(model.id))
        return [schema.model_validate(row) for row in rows]


def list_scenario_presets(*, session: Session | None = None) -> list[schemas.Scenario]:
    with _session(session) as db:
        rows = db.scalars(
            select(models.Scenario)
            .where(models.Scenario.preset_code.is_not(None), models.Scenario.farm_id.is_(None))
            .order_by(models.Scenario.preset_code)
        ).all()
        return [schemas.Scenario.model_validate(row) for row in rows]
