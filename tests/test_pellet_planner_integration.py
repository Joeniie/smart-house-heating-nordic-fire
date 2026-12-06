from custom_components.smart_house_heating_nordic_fire.models import Settings
from custom_components.smart_house_heating_nordic_fire.planner import compute_snapshot


def test_pellet_heat_cost_is_compared_without_gas_tariff():
    result = compute_snapshot(
        Settings(),
        electricity=0.60,
        gas=None,
        outside=5.0,
        inside=19.0,
        target=20.0,
        boiler_heat_cost=0.10030864197530865,
    )
    assert result.gas_heat_price == 0.10030864197530865
    assert result.strategy == "gas"
    assert result.gas_hourly_cost is not None


def test_pellet_heat_cost_can_lose_to_cheap_electricity():
    result = compute_snapshot(
        Settings(),
        electricity=0.10,
        gas=None,
        outside=7.0,
        inside=20.0,
        target=20.0,
        boiler_heat_cost=0.10030864197530865,
    )
    assert result.strategy == "hp"
