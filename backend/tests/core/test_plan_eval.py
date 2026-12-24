"""Цена излишка корма и сборка денежного потока плана."""

import numpy as np
import pytest

from agroshift_core.plan_eval import (
    Conditions,
    CropParams,
    FarmEcon,
    Noise,
    PlanPart,
    evaluate_plan,
)

ZERO = (0.0,) * 12
OCTOBER = (*(0.0,) * 9, 1.0, 0.0, 0.0)


def crop(crop_id: str, price: float | None, dm_share: float) -> CropParams:
    return CropParams(crop_id, 10.0, price, ZERO, OCTOBER, is_feed=True, dm_share=dm_share)


CROPS = {"hay": crop("hay", 18_000, 0.85), "silage": crop("silage", 4_000, 0.35)}
ECON = FarmEcon(0, 0, ZERO, ZERO, ZERO, ZERO, ZERO, 0.0, 10_000)
NOISE = Noise(price={k: np.ones(2) for k in (*CROPS, "milk")}, feed=np.ones(2))


def part(crop_id: str) -> PlanPart:
    water = np.zeros((2, 36))
    return PlanPart(f"field-{crop_id}", crop_id, 1.0, np.ones(2), water, water)


def feed_sales(order, crops=CROPS, **conditions) -> float:
    result = evaluate_plan([part(c) for c in order], crops, ECON, Conditions(**conditions), NOISE)
    return float(result.flows["feed_sales"].sum(axis=1)[0])


def test_surplus_price_does_not_depend_on_field_order():
    assert feed_sales(["hay", "silage"]) == pytest.approx(feed_sales(["silage", "hay"]))


def test_surplus_is_sold_at_harvest_weighted_price():
    # без скота продаётся весь урожай: 10 т × 18 000 + 10 т × 4 000
    assert feed_sales(["hay", "silage"]) == pytest.approx(10 * 18_000 + 10 * 4_000)
    assert feed_sales(["hay"]) == pytest.approx(180_000)


def test_crop_price_factor_applies_to_surplus():
    assert feed_sales(["hay"], price_factors={"hay": 0.5}) == pytest.approx(90_000)


def test_unknown_feed_price_is_reported_not_counted_as_zero():
    crops = {**CROPS, "silage": crop("silage", None, 0.35)}
    result = evaluate_plan([part("hay"), part("silage")], crops, ECON, Conditions(), NOISE)
    assert "price:feed_surplus" in result.unknown_inputs
