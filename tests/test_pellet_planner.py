import pytest

from custom_components.smart_house_heating_nordic_fire.fuel_cost import PelletFuel
from custom_components.smart_house_heating_nordic_fire.pellet_planner import compute_pellet_plan


def test_default_pellet_cost_is_based_on_bag_purchase_values():
    plan = compute_pellet_plan(None, None)
    assert plan.pellet_cost_per_kwh == pytest.approx(6.50 / (15 * 4.8 * 0.90))
    assert plan.selected_source == "pellet"
    assert plan.heat_pump_cost_per_kwh is None


def test_selects_heat_pump_when_useful_heat_is_cheaper():
    plan = compute_pellet_plan(0.20, 3.0)
    assert plan.selected_source == "heat_pump"


def test_selects_pellet_when_useful_heat_is_cheaper():
    plan = compute_pellet_plan(0.60, 2.0)
    assert plan.selected_source == "pellet"


def test_tie_prefers_pellet():
    pellet_cost = PelletFuel().cost_per_useful_kwh
    plan = compute_pellet_plan(pellet_cost * 3, 3)
    assert plan.selected_source == "pellet"


def test_invalid_heat_pump_inputs_are_rejected():
    with pytest.raises(ValueError):
        compute_pellet_plan(0.20, 0)
