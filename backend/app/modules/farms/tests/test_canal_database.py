"""Canal flows on a real PostGIS schema: seed, supply edits, coordination, answers."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

from app import models
from app.db.session import get_db
from app.main import app
from app.modules.farms import service as farms_service
from app.modules.farms.demo import FARM_ID
from app.modules.farms.seed import seed_farms
from app.modules.water import sources
from scripts.canal_seed import SEASON, seed_canal_demo

pytestmark = pytest.mark.db
API = "/api/v1"
AVP = {"X-Demo-Role": "avp"}


@pytest.fixture
def seeded(db):
    seed_farms(db)
    canal = seed_canal_demo(db)
    app.dependency_overrides[get_db] = lambda: db
    try:
        yield db, canal, TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)
        sources.clear_cache()


def canal_farm(db):
    return db.scalar(select(models.Farm).where(models.Farm.name == "Хозяйство 01"))


def test_repeated_canal_seed_keeps_user_edits(seeded):
    db, canal, _ = seeded
    farm = canal_farm(db)
    farm.consent_canal_plan = False
    supply = db.scalar(select(models.SupplySchedule).where(
        models.SupplySchedule.canal_id == canal.id, models.SupplySchedule.decade_index == 20))
    supply.volume_m3 = 777.0
    right = db.scalar(select(models.WaterRight).where(models.WaterRight.farm_id == farm.id))
    right.limit_m3 = 5_555.0
    field = db.scalar(select(models.Field).where(models.Field.farm_id == farm.id))
    season = db.scalar(select(models.CropSeason).where(models.CropSeason.field_id == field.id))
    season.sowing_date = season.sowing_date.replace(month=5, day=20)
    db.flush()
    fields = db.scalar(select(func.count()).select_from(models.Field))
    seed_canal_demo(db)
    db.flush()
    db.expire_all()
    assert canal_farm(db).consent_canal_plan is False
    assert supply.volume_m3 == 777.0
    assert right.limit_m3 == 5_555.0
    assert (season.sowing_date.month, season.sowing_date.day) == (5, 20)
    assert db.scalar(select(func.count()).select_from(models.Field)) == fields


def test_seeded_canal_fields_can_be_edited(seeded):
    db, _, client = seeded
    for name in ("Хозяйство 01", "Хозяйство 04"):
        farm = db.scalar(select(models.Farm).where(models.Farm.name == name))
        body = client.get(f"{API}/farms/{farm.id}").json()["fields"][0]
        r = client.patch(f"{API}/farms/{farm.id}/fields/{body['id']}",
                         json={"geometry": body["geometry"], "area_ha": body["area_ha"]})
        assert r.status_code == 200, r.text


def test_demand_follows_supply_saved_after_the_plan(seeded):
    _, canal, client = seeded
    url = f"{API}/canals/{canal.id}"
    plan = client.post(f"{url}/coordinate", json={"season": SEASON}, headers=AVP)
    assert plan.status_code == 201, plan.text
    before = client.get(f"{url}/demand?season={SEASON}").json()
    assert before["supply_changed"] is False
    client.put(f"{url}/supply", headers=AVP,
               json={"season": SEASON, "decades": [{"decade": 21, "volume_m3": 1}]})
    after = client.get(f"{url}/demand?season={SEASON}").json()
    row = after["decades"][20]
    assert after["supply_changed"] is True
    assert row["supply_head_m3"] == 1
    assert row["deficit_after_m3"] == pytest.approx(row["demand_head_after_m3"] - 1)
    assert after["peak_deficit_after_m3"] >= row["deficit_after_m3"]
    # сам план — документ: его числа не переписываются
    stored = client.get(f"{API}/canal-plans/{plan.json()['id']}").json()
    assert stored["summary"]["decades"][20]["supply_head_m3"] == 14_000


def test_missing_canal_water_is_charged_once(seeded):
    """Если канал даёт всю воду, доход — потенциальный: лимит хозяйства его уже не режет."""
    db, canal, client = seeded
    url = f"{API}/canals/{canal.id}"
    client.put(f"{url}/supply", headers=AVP, json={"season": SEASON, "decades": [
        {"decade": d, "volume_m3": 10_000_000} for d in range(1, 37)]})

    from app.services.canal import _simulate_canal_farms

    def incomes():
        sims, *_ = _simulate_canal_farms(db, canal, SEASON, include_shifts=False)
        return {s.farm_id: s.expected_income_som for s in sims}

    full = incomes()
    for right in db.scalars(select(models.WaterRight).where(
            models.WaterRight.canal_id == canal.id)):
        right.limit_m3 = 1_000.0
    db.flush()
    assert incomes() == full
    assert sum(full.values()) > 0


def test_plan_is_agreed_only_after_every_farm_agrees(seeded):
    _, canal, client = seeded
    plan = client.post(f"{API}/canals/{canal.id}/coordinate", json={"season": SEASON},
                       headers=AVP).json()
    ids = [p["id"] for p in plan["proposals"]]
    statuses = [
        client.post(f"{API}/canal-proposals/{i}:respond", json={"response": "agree"})
        .json()["plan_status"]
        for i in ids
    ]
    assert statuses == ["proposed"] * (len(ids) - 1) + ["agreed"]
    again = client.post(f"{API}/canal-proposals/{ids[0]}:respond", json={"response": "reject"})
    assert again.status_code == 409


def test_farm_write_clears_the_water_module_cache(seeded):
    _, _, client = seeded
    sources._farm_cache["stale"] = (0.0, None)
    assert client.patch(f"{API}/farms/{FARM_ID}", json={"name": "Асан"}).status_code == 200
    assert not sources._farm_cache


def test_number_of_queries_does_not_grow_with_farms(seeded):
    db, _, client = seeded
    count = [0]
    connection = db.connection()

    def hook(*_):
        count[0] += 1

    event.listen(connection, "before_cursor_execute", hook)
    try:
        def queries(limit: int) -> int:
            db.expire_all()
            count[0] = 0
            assert client.get(f"{API}/farms?limit={limit}").status_code == 200
            return count[0]

        assert queries(20) == queries(2)
        db.expire_all()
        count[0] = 0
        assert client.get(f"{API}/catalog/crops").status_code == 200
        assert count[0] <= 6
    finally:
        event.remove(connection, "before_cursor_execute", hook)


def test_farm_assets_endpoints(seeded):
    db, _, client = seeded
    farm = farms_service.get_farm(FARM_ID, session=db)
    herds = client.get(f"{API}/farms/{FARM_ID}/herds").json()
    assert [h["head_count"] for h in herds] == [h.head_count for h in farm.herds]
    orchards = client.get(f"{API}/farms/{FARM_ID}/orchards").json()
    assert [o["id"] for o in orchards] == [str(o.id) for o in farm.orchards]
    db.add(models.Equipment(farm_id=FARM_ID, type="tractor", ownership="coop"))
    db.add(models.Obligation(farm_id=FARM_ID, type="loan",
                             amounts_by_month=[{"month": "2027-04", "amount_som": 15_000}]))
    db.flush()
    equipment = client.get(f"{API}/farms/{FARM_ID}/equipment").json()
    assert [(e["type"], e["ownership"]) for e in equipment] == [("tractor", "coop")]
    debts = client.get(f"{API}/farms/{FARM_ID}/obligations").json()
    assert debts[0]["amounts_by_month"] == [{"month": "2027-04", "amount_som": 15_000}]
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.get(f"{API}/farms/{missing}/equipment").status_code == 404
