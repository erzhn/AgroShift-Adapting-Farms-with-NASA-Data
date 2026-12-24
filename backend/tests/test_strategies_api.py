"""API модуля «Стратегии и деньги»: генерация, деньги, стресс-тест, точки поломки."""

import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app
from app.services import strategies as service

client = TestClient(app)
API = "/api/v1"
PCT = ("p10", "p50", "p90")


@pytest.fixture(autouse=True)
def clean_store(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "runs_dir", tmp_path)
    service._records.clear()
    service._engines.clear()


def generate(**body) -> dict:
    r = client.post(f"{API}/farms/demo/strategies:generate", json=body or None)
    assert r.status_code == 200, r.text
    return r.json()


def strategy(gen: dict, kind: str) -> dict:
    return next(s for s in gen["strategies"] if kind in s["types"])


def test_generate_returns_strategies_and_my_plan():
    gen = generate()
    kinds = [k for s in gen["strategies"] for k in s["types"]]
    assert sorted(kinds) == ["income", "resilient", "user", "water_light"]
    assert 1 < gen["schemes_checked"] <= 500
    assert gen["provenance"]["n_samples"] == 30 == len(gen["provenance"]["years"])
    for s in gen["strategies"]:
        m = s["metrics"]
        assert m["income_som"]["p10"] <= m["income_som"]["p50"] <= m["income_som"]["p90"]
        assert all(isinstance(m["income_som"][p], int) for p in PCT)  # деньги — целые сомы
        assert 0 <= m["cash_gap"]["probability"] <= 1
        assert s["summary_ru"] and s["summary_en"]
    assert strategy(gen, "user")["summary_ru"] == "Текущий план без изменений"
    # оптимизированные стратегии держат резерв семьи, текущий план — нет
    assert strategy(gen, "income")["metrics"]["cash_gap"]["probability"] <= 0.10
    assert strategy(gen, "resilient")["metrics"]["cash_gap"]["probability"] <= 0.05
    assert "cash_gap_risk" in strategy(gen, "user")["flags"]


def test_goals_are_respected():
    gen = generate()
    income, resilient = strategy(gen, "income"), strategy(gen, "resilient")
    water = strategy(gen, "water_light")
    assert resilient["metrics"]["cvar10_som"] >= 0
    assert water["metrics"]["peak_water_m3"] <= income["metrics"]["peak_water_m3"]
    assert water["metrics"]["peak_water_m3"] <= resilient["metrics"]["peak_water_m3"]


def test_reproducible_same_seed_same_hash():
    first = generate(seed=7)
    service._records.clear()
    service._engines.clear()
    for path in get_settings().runs_dir.glob("*.json"):
        path.unlink()
    second = generate(seed=7)
    assert first["result_hash"] == second["result_hash"]
    assert first == second
    assert generate(seed=8)["result_hash"] != first["result_hash"]


def test_runs_survive_restart():
    gen = generate()
    service._records.clear()
    service._engines.clear()
    run_id = strategy(gen, "user")["run_id"]
    assert client.get(f"{API}/runs/{run_id}/cashflow").status_code == 200


def test_get_strategy():
    gen = generate()
    for s in gen["strategies"]:
        r = client.get(f"{API}/strategies/{s['id']}")
        assert r.status_code == 200
        assert r.json() == s


def test_unknown_ids_return_problem_json():
    for url in ("/strategies/s_0000000000_user", "/runs/nope/cashflow", "/runs/r_../breakpoints"):
        r = client.get(API + url)
        assert r.status_code == 404
        assert r.headers["content-type"].startswith("application/problem+json")
    assert client.post(f"{API}/runs/r_0000000000_user/stress", json={}).status_code == 404


def test_cashflow_by_month_with_gap_marker():
    gen = generate()
    cf = client.get(f"{API}/runs/{strategy(gen, 'user')['run_id']}/cashflow").json()
    assert [m["month"] for m in cf["months"]] == list(range(1, 13))
    for m in cf["months"]:
        assert m["cash"]["p10"] <= m["cash"]["p50"] <= m["cash"]["p90"]
    # остаток сходится: Cash_m = Cash_{m-1} + поступления − расходы (по средним)
    assert cf["gap"]["first_month"] == 10  # у текущего плана деньги кончаются в октябре
    october = cf["months"][9]
    assert october["cash"]["p50"] < cf["reserve_som"]
    assert october["components"]["feed_purchase"] < 0
    assert cf["gap"]["financing_needed_som"] == cf["reserve_som"] - october["cash"]["p50"]
    ok = client.get(f"{API}/runs/{strategy(gen, 'resilient')['run_id']}/cashflow").json()
    assert ok["gap"]["first_month"] is None


def test_stress_original_breaks_fixed_holds_within_two_seconds():
    gen = generate()
    run_id = strategy(gen, "user")["run_id"]
    body = {"water_supply_factor": 0.8, "feed_price_factor": 1.4}
    started = time.perf_counter()
    r = client.post(f"{API}/runs/{run_id}/stress", json=body)
    assert time.perf_counter() - started < 2.0
    assert r.status_code == 200, r.text
    st = r.json()
    a, b, c = st["baseline"], st["stressed"], st["fixed"]
    assert b["income_som"]["p50"] < a["income_som"]["p50"]
    assert st["damage_som"] == a["income_som"]["p50"] - b["income_som"]["p50"]
    assert st["fix_needed"] and st["fix_found"]
    assert b["cash_gap"]["first_month"] is not None  # исходный план ломается
    assert c["cash_gap"]["first_month"] is None  # исправленный выдерживает
    assert st["adaptation_gain_som"] == c["income_som"]["p50"] - b["income_som"]["p50"]
    assert st["answers"]["fix_summary_ru"]
    assert st["answers"]["water_decade"]["decade"] in range(1, 37)
    assert st["answers"]["vulnerable_field"]["yield_loss"] > 0
    assert st["answers"]["feed_extra_purchase_som"] > 0  # корм подорожал на 40%


def test_when_no_scheme_holds_reserve_strategies_come_with_financing():
    # оплата через 120 дней, дорогой корм, дешёвая продукция: резерв не держит ни одна схема
    gen = generate(
        scenario={"payment_delay_days": 120, "feed_price_factor": 1.5, "price_factor": 0.6}
    )
    built = [s for s in gen["strategies"] if "user" not in s["types"]]
    assert built, gen["excluded"]
    for s in built:
        fin = s["financing"]
        assert "needs_financing" in s["flags"]
        assert fin["amount_som"] > 0 and fin["month"] in range(1, 13)
    kinds = {k for s in gen["strategies"] for k in s["types"]}
    assert kinds | {x["type"] for x in gen["excluded"]} == {
        "user",
        "income",
        "resilient",
        "water_light",
    }


def test_stress_reports_financing_when_crop_change_is_not_enough():
    gen = generate()
    run_id = strategy(gen, "user")["run_id"]
    body = {"payment_delay_days": 120, "feed_price_factor": 1.5, "water_supply_factor": 0.7}
    st = client.post(f"{API}/runs/{run_id}/stress", json=body).json()
    assert st["fix_needed"]
    plan = st["fixed"] or st["stressed"]
    if plan["cash_gap"]["probability"] > 0.10:
        assert st["fixed_financing"]["amount_som"] > 0
    else:
        assert st["fixed_financing"] is None


def test_stress_at_base_conditions_changes_nothing():
    gen = generate()
    st = client.post(f"{API}/runs/{strategy(gen, 'resilient')['run_id']}/stress", json={}).json()
    assert st["damage_som"] == 0
    assert st["baseline"]["cash_p50"] == st["stressed"]["cash_p50"]
    assert not st["fix_needed"]


def test_less_water_never_raises_income_or_lowers_losses():
    gen = generate()
    run_id = strategy(gen, "income")["run_id"]
    incomes, losses = [], []
    for factor in (1.0, 0.9, 0.8, 0.7, 0.6):
        body = {"water_supply_factor": factor, "with_fix": False}
        st = client.post(f"{API}/runs/{run_id}/stress", json=body).json()
        incomes.append(st["stressed"]["income_som"]["p50"])
        losses.append(max(f["yield_loss"] for f in st["stressed"]["field_losses"]))
        assert st["fixed"] is None
    assert incomes == sorted(incomes, reverse=True)
    assert losses == sorted(losses)


def test_stress_validates_slider_range():
    gen = generate()
    r = client.post(f"{API}/runs/{gen['strategies'][0]['run_id']}/stress",
                    json={"water_supply_factor": 0.1})
    assert r.status_code == 422


def test_breakpoints_sorted_with_historical_frequency():
    gen = generate()
    run_id = strategy(gen, "income")["run_id"]
    bp = client.get(f"{API}/runs/{run_id}/breakpoints").json()
    assert bp["base_violation"] is None
    points = bp["breakpoints"]
    assert points
    margins = [p["safety_margin_sigma"] for p in points]
    assert margins == sorted(margins)
    water = next(p for p in points if p["factor"] == "water_supply_factor")
    assert water["delta"] < 0 and water["unit"] == "percent"
    assert water["historical_frequency"]["of"] == 30
    assert 0 <= water["historical_frequency"]["count"] <= 30
    # порог действительно ломает план, а условия чуть мягче — ещё нет
    for factor in (water["threshold_value"], water["threshold_value"] + 0.02):
        st = client.post(f"{API}/runs/{run_id}/stress",
                         json={"water_supply_factor": factor, "with_fix": False}).json()
        broke = (
            st["stressed"]["cash_gap"]["first_month"] is not None
            or max(f["yield_loss"] for f in st["stressed"]["field_losses"])
            > bp["yield_loss_limit"]
        )
        assert broke == (factor == water["threshold_value"])
    assert client.get(f"{API}/runs/{run_id}/breakpoints").json() == bp  # из кэша — то же


def test_breakpoints_of_broken_plan_report_base_violation():
    gen = generate()
    bp = client.get(f"{API}/runs/{strategy(gen, 'user')['run_id']}/breakpoints").json()
    assert bp["base_violation"] == {
        "violated_constraint": "cash_gap", "month": 10, "field_id": None, "field_name": None,
    }
    assert bp["breakpoints"] == []


def test_run_summary_contract_for_ai():
    gen = generate()
    run_id = strategy(gen, "income")["run_id"]
    summary = service.get_run_summary(run_id)
    assert summary.run_id == run_id and summary.breakpoints is None
    assert summary.metrics.income_som.p50 == strategy(gen, "income")["metrics"]["income_som"]["p50"]
    client.get(f"{API}/runs/{run_id}/breakpoints")
    assert service.get_run_summary(run_id).breakpoints


def test_generate_with_scenario_gives_other_run():
    base = generate()
    dry = generate(scenario={"water_supply_factor": 0.7})
    assert dry["generation_id"] != base["generation_id"]
    assert (
        strategy(dry, "user")["metrics"]["max_yield_loss"]
        > strategy(base, "user")["metrics"]["max_yield_loss"]
    )


# --- неизменность прогона, полный отпечаток входов, отказ модели воды


def change_inputs(monkeypatch, change):
    """Подменить хозяйство, как если бы его данные изменили в базе."""
    original = service.load_inputs
    monkeypatch.setattr(service, "load_inputs", lambda farm_id: change(original(farm_id)))


def with_crop(inputs, **changes):
    crop_id = inputs.fields[-1].crop_id
    return replace(inputs, crops={**inputs.crops, crop_id: replace(inputs.crops[crop_id],
                                                                   **changes)})


@pytest.mark.parametrize("changes", [
    {"sowing_mmdd": (6, 10)}, {"kc": (0.5, 1.3, 0.9)}, {"ky": 2.0},
    {"stage_days": (10, 20, 30, 40)}, {"repeat_allowed": False},
])
def test_any_input_change_gives_new_generation(monkeypatch, changes):
    before = generate()
    change_inputs(monkeypatch, lambda inputs: with_crop(inputs, **changes))
    assert generate()["generation_id"] != before["generation_id"]


def test_old_run_is_not_recalculated_on_changed_farm(monkeypatch):
    run_id = strategy(generate(), "user")["run_id"]
    change_inputs(monkeypatch, lambda i: replace(
        i, econ=replace(i.econ, opening_cash_som=i.econ.opening_cash_som + 500_000)))
    for method, path in (("get", "cashflow"), ("get", "feed"), ("get", "breakpoints"),
                         ("get", "metrics"), ("post", "stress")):
        r = getattr(client, method)(f"{API}/runs/{run_id}/{path}")
        assert r.status_code == 409, path
        assert r.json()["type"].endswith("/stale-run")


def test_water_model_failure_is_an_error_not_silent_stub(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("нет снимка")

    change_inputs(monkeypatch, lambda i: replace(
        i, _water_fn=broken, status={**i.status, "water": "service"}))
    r = client.post(f"{API}/farms/demo/strategies:generate")
    assert r.status_code == 503
    assert "Модель воды" in r.json()["detail"]


# --- сценарий «как год N»


def test_climate_year_changes_result_and_unknown_year_is_rejected():
    base = generate()
    years = base["provenance"]["years"]
    dry = generate(scenario={"climate_year": years[0]})
    assert dry["scenario"]["climate_year"] == years[0]
    assert dry["generation_id"] != base["generation_id"]
    # погода одна на все выборки: вода не разбросана между перцентилями
    water = strategy(dry, "user")["metrics"]["gross_water_m3"]
    assert water["p10"] == water["p50"] == water["p90"]
    r = client.post(f"{API}/farms/demo/strategies:generate",
                    json={"scenario": {"climate_year": max(years) + 1}})
    assert r.status_code == 422 and "нет в снимке" in r.json()["detail"]
    run_id = strategy(base, "user")["run_id"]
    stressed = client.post(f"{API}/runs/{run_id}/stress", json={"climate_year": years[0]})
    assert stressed.status_code == 200, stressed.text
    points = client.get(f"{API}/runs/{strategy(dry, 'user')['run_id']}/breakpoints")
    assert points.status_code == 200, points.text


@pytest.mark.parametrize("scenario", [
    {"water_months": [13]}, {"water_months": [0]}, {"price_factors": {"milk": -1}},
    {"price_factors": {"milk": 50}},
])
def test_scenario_bounds(scenario):
    r = client.post(f"{API}/farms/demo/strategies:generate", json={"scenario": scenario})
    assert r.status_code == 422


# --- «Мой вариант», прогон через сценарий, корма


def other_crop(gen: dict) -> tuple[str, str]:
    """Поле и культура, которую на нём можно посеять вместо текущей."""
    field = gen["field_options"][-1]
    assert field["crops"][0]["crop_id"] == field["current_crop_id"]
    return field["field_id"], field["crops"][1]["crop_id"]


def test_user_plan_with_chosen_crop():
    field_id, crop_id = other_crop(generate())
    body = {"farm_id": "demo", "choices": [{"field_id": field_id, "crop_id": crop_id}]}
    r = client.post(f"{API}/strategies", json=body)
    assert r.status_code == 201, r.text
    mine = r.json()
    assert mine["types"] == ["user"]
    chosen = next(d for d in mine["decisions"] if d["field_id"] == field_id)
    assert (chosen["crop_id"], chosen["action"]) == (crop_id, "switch")
    assert client.post(f"{API}/strategies", json=body).json() == mine
    assert client.get(f"{API}/strategies/{mine['id']}").json() == mine
    assert client.get(f"{API}/runs/{mine['run_id']}/cashflow").status_code == 200


def test_user_plan_without_changes_equals_current_plan():
    current = strategy(generate(), "user")
    mine = client.post(f"{API}/strategies", json={"farm_id": "demo", "choices": []}).json()
    assert mine["metrics"]["income_som"] == current["metrics"]["income_som"]
    assert mine["summary_ru"] == "Текущий план без изменений"


def test_user_plan_rejects_unknown_field_and_crop():
    field_id, crop_id = other_crop(generate())
    for choices in ([{"field_id": "nope", "crop_id": crop_id}],
                    [{"field_id": field_id, "crop_id": "nope"}],
                    [{"field_id": field_id, "crop_id": crop_id}] * 2):
        r = client.post(f"{API}/strategies", json={"farm_id": "demo", "choices": choices})
        assert r.status_code == 422, choices


def test_run_strategy_through_scenario():
    source = strategy(generate(), "income")
    body = {"strategy_id": source["id"], "scenario": {"water_supply_factor": 0.7}}
    r = client.post(f"{API}/runs", json=body)
    assert r.status_code == 201, r.text
    dry = r.json()
    assert dry["id"] != source["id"] and dry["decisions"] == source["decisions"]
    assert dry["metrics"]["income_som"]["p50"] < source["metrics"]["income_som"]["p50"]
    metrics = client.get(f"{API}/runs/{dry['run_id']}/metrics").json()
    assert metrics["metrics"] == dry["metrics"]
    # исходный прогон не изменился
    assert client.get(f"{API}/strategies/{source['id']}").json() == source


def test_feed_balance_by_month():
    source = strategy(generate(), "user")
    feed = client.get(f"{API}/runs/{source['run_id']}/feed").json()
    assert [m["month"] for m in feed["months"]] == list(range(1, 13))
    assert feed["self_sufficiency"] == source["metrics"]["feed_self_sufficiency"]
    assert feed["purchase_som"] == source["metrics"]["feed_purchase_som"]
    assert all(m["stock_t"]["p10"] <= m["stock_t"]["p90"] for m in feed["months"])
