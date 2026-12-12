"""Tests for comparing pellet and heat-pump cost per useful kWh."""

import pytest

from custom_components.smart_house_heating_nordic_fire.fuel_cost import (
    PelletFuel,
    compare_heat_costs,
    heat_pump_cost_per_useful_kwh,
)


def test_user_pellet_parameters_give_expected_useful_heat_cost():
    pellet = PelletFuel(
        price_per_bag_eur=6.50,
        bag_weight_kg=15,
        energy_kwh_per_kg=4.8,
        efficiency=0.90,
    )
    assert pellet.useful_heat_kwh_per_bag == pytest.approx(64.8)
    assert pellet.cost_per_useful_kwh == pytest.approx(0.1003086419753)


def test_pellet_fuel_from_options_uses_configured_bag_price():
    pellet = PelletFuel.from_options({"pellet_bag_price_eur": 7.25})
    assert pellet.price_per_bag_eur == 7.25
    assert pellet.bag_weight_kg == 15.0
    assert pellet.energy_kwh_per_kg == 4.8
    assert pellet.efficiency == 0.90


def test_pellet_fuel_from_options_uses_safe_defaults():
    assert PelletFuel.from_options({}) == PelletFuel()


def test_heat_pump_cost_uses_electricity_price_divided_by_cop():
    assert heat_pump_cost_per_useful_kwh(0.30, 3.0) == pytest.approx(0.10)


def test_cheapest_source_is_selected_on_useful_heat_cost():
    pellet = PelletFuel()
    assert compare_heat_costs(pellet, 0.20, 3.0) == "heat_pump"
    assert compare_heat_costs(pellet, 0.40, 3.0) == "pellet"


def test_equal_cost_prefers_pellets_to_avoid_unnecessary_switching():
    pellet = PelletFuel()
    matching_electricity_price = pellet.cost_per_useful_kwh * 3
    assert compare_heat_costs(pellet, matching_electricity_price, 3) == "pellet"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"price_per_bag_eur": 0},
        {"bag_weight_kg": 0},
        {"energy_kwh_per_kg": 0},
        {"efficiency": 0},
        {"efficiency": 1.01},
        {"price_per_bag_eur": float("nan")},
    ],
)
def test_invalid_pellet_parameters_are_rejected(kwargs):
    with pytest.raises(ValueError):
        PelletFuel(**kwargs)


def test_invalid_heat_pump_cop_is_rejected():
    with pytest.raises(ValueError, match="COP"):
        heat_pump_cost_per_useful_kwh(0.25, 0)
