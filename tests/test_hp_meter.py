"""Measured air-conditioning energy: costs and learning the airco's real use."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.smart_house_heating_nordic_fire.config_flow import validate_config
from custom_components.smart_house_heating_nordic_fire.coordinator import (
    HeatingCoordinator,
    planning_settings,
)
from custom_components.smart_house_heating_nordic_fire.models import Settings

BASE = {"price_source": "energyzero"}

METER, HP, PELLET = "sensor.airco_energy_today", "climate.airco", "climate.pelletkachel"
STATUS = "sensor.pelletkachel_status"
START = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def metered(pellet_status="OFF", airco_mode="heat", **options):
    item = object.__new__(HeatingCoordinator)
    item.options = {"hp_energy_entity_id": METER, "pellet_status_entity_id": STATUS, **options}
    item.settings = SimpleNamespace(
        timezone="Europe/Amsterdam",
        heat_pump=SimpleNamespace(climate_entity_id=HP, capacity_kw=4.5),
        sources=(
            SimpleNamespace(kind="hp", climate_entity_id=HP),
            SimpleNamespace(kind="gas", climate_entity_id=PELLET),
        ),
    )
    item.plan = None
    item.last_advice = SimpleNamespace(
        slots=(
            SimpleNamespace(
                start=START - timedelta(hours=1),
                end=START + timedelta(hours=3),
                electricity_price=0.30,
                hp_hourly_cost=0.25,
                gas_hourly_cost=0.60,
                heat_demand_kw=1.5,
                cop=3.0,
            ),
        )
    )
    item._pellet_bag_price = 6.0
    item.states = {
        HP: SimpleNamespace(state=airco_mode, attributes={"hvac_action": "idle"}),
        PELLET: SimpleNamespace(state="heat", attributes={}),
        STATUS: SimpleNamespace(state=pellet_status, attributes={}),
    }
    item.hass = SimpleNamespace(states=SimpleNamespace(get=item.states.get))
    item.cost_history = []
    item.cost_store = SimpleNamespace(async_save=AsyncMock())
    item.learning_store = SimpleNamespace(async_save=AsyncMock())
    item.hp_usage_factor = 1.0
    item.hp_learning_samples = 0
    item.hp_learning_updated_at = None
    item._learn_measured = item._learn_expected = item._learn_minutes = 0.0
    item._energy_last = None
    item._cost_last_at = None
    return item


def meter(item, value, unit="kWh"):
    item.states[METER] = SimpleNamespace(state=str(value), attributes={"unit_of_measurement": unit})


async def run(item, readings, step=timedelta(minutes=1)):
    now = START
    for value in readings:
        meter(item, value)
        await HeatingCoordinator._record_daily_cost(item, now)
        now += step
    return now


@pytest.mark.asyncio
async def test_metered_airco_cost_uses_kwh_times_price_even_when_idle():
    item = metered()
    await run(item, [1.0, 1.1, 1.3])
    record = item.cost_history[0]
    assert record["hp_kwh"] == pytest.approx(0.3)
    assert record["sources"]["hp"] == pytest.approx(0.3 * 0.30)
    assert record["basis"] == "measured_hp_estimated_pellet"
    assert item.cost_activity["hp_meter_kwh"] == pytest.approx(0.2)


@pytest.mark.asyncio
async def test_daily_meter_reset_and_units_are_handled():
    item = metered()
    await run(item, [5.0, 0.05])  # Midnight: the new value is the usage.
    assert item.cost_history[0]["hp_kwh"] == pytest.approx(0.05)
    item = metered()
    meter(item, 1000, "Wh")
    await HeatingCoordinator._record_daily_cost(item, START)
    meter(item, 1500, "Wh")
    await HeatingCoordinator._record_daily_cost(item, START + timedelta(minutes=1))
    assert item.cost_history[0]["hp_kwh"] == pytest.approx(0.5)


@pytest.mark.asyncio
async def test_meter_glitches_and_outages_fall_back_to_the_estimate():
    item = metered()
    item.states[HP] = SimpleNamespace(state="heat", attributes={"hvac_action": "heating"})
    await run(item, [1.0, 50.0])  # A 49 kWh jump in one minute is not usage.
    assert "hp_kwh" not in item.cost_history[0]
    assert item.cost_history[0]["sources"]["hp"] == pytest.approx(0.25 / 60, abs=1e-4)
    item.states[METER] = SimpleNamespace(state="unavailable", attributes={})
    await HeatingCoordinator._record_daily_cost(item, START + timedelta(minutes=2))
    assert item.cost_history[0]["sources"]["hp"] == pytest.approx(2 * 0.25 / 60, abs=1e-4)


@pytest.mark.asyncio
async def test_learning_raises_the_factor_when_the_airco_uses_more_than_modelled():
    item = metered()
    # Model: min(4.5, 1.5) / 3.0 = 0.5 kWh per hour; the meter shows 1.0 kWh.
    await run(item, [round(i / 60, 6) for i in range(62)])
    assert item.hp_learning_samples == 1
    assert item.hp_usage_factor == pytest.approx(2**0.1, abs=1e-3)
    item.learning_store.async_save.assert_awaited()


@pytest.mark.asyncio
async def test_learning_skips_hours_with_the_pellet_stove_burning():
    item = metered(pellet_status="WORK")
    await run(item, [round(i / 60, 6) for i in range(62)])
    assert item.hp_learning_samples == 0
    assert item.hp_usage_factor == 1.0


@pytest.mark.asyncio
async def test_learning_can_be_disabled_and_skips_airco_off():
    item = metered(hp_learning_enabled=False)
    await run(item, [round(i / 60, 6) for i in range(62)])
    assert item.hp_learning_samples == 0
    item = metered(airco_mode="off")
    await run(item, [round(i / 60, 6) for i in range(62)])
    assert item.hp_learning_samples == 0


@pytest.mark.asyncio
async def test_learning_factor_stays_within_bounds():
    item = metered()
    item.hp_usage_factor = 1.99
    await run(item, [round(i / 10, 6) for i in range(62)])  # Far above the model.
    assert item.hp_usage_factor == 2.0


@pytest.mark.asyncio
async def test_manual_correction_resets_learning():
    item = metered()
    item.async_tick = AsyncMock()
    item.hp_learning_samples = 7
    await HeatingCoordinator.async_set_hp_usage_factor(item, 100)
    assert item.hp_usage_factor == 1.0 and item.hp_learning_samples == 0
    with pytest.raises(HomeAssistantError):
        await HeatingCoordinator.async_set_hp_usage_factor(item, 300)


def test_planning_settings_lower_the_cop_when_the_airco_uses_more():
    settings = Settings()
    item = SimpleNamespace(settings=settings, hp_usage_factor=1.0)
    assert planning_settings(item) is settings
    item.hp_usage_factor = 1.25
    assert planning_settings(item).heat_pump.cop_correction == pytest.approx(80.0)
    assert planning_settings(item).boiler == settings.boiler


@pytest.mark.parametrize("value", ["", None, METER])
def test_energy_sensor_option_accepts_empty_or_a_sensor(value):
    result = validate_config({**BASE, "hp_energy_entity_id": value})
    assert result["hp_energy_entity_id"] == (value or "")


def test_energy_sensor_option_rejects_other_domains():
    with pytest.raises(ValueError):
        validate_config({**BASE, "hp_energy_entity_id": "climate.airco"})


@pytest.mark.asyncio
async def test_hours_in_which_the_airco_mostly_stood_still_are_not_learned():
    item = metered()
    # 0.1 kWh in an hour (100 W on average): idle in heat mode, not a real run.
    await run(item, [round(i / 600, 6) for i in range(62)])
    assert item.hp_learning_samples == 0
    assert item.hp_usage_factor == 1.0


@pytest.mark.asyncio
async def test_learning_from_the_old_method_is_discarded():
    item = metered()
    item.store = item.history_store = item.cost_store = SimpleNamespace(
        async_load=AsyncMock(return_value=None)
    )
    item.stock_store = SimpleNamespace(async_load=AsyncMock(return_value=None))
    item.learning_store = SimpleNamespace(
        async_load=AsyncMock(return_value={"factor": 0.56, "samples": 6})
    )
    item.history = []
    item.options = {**item.options, "min_dwell_seconds": 900}
    item.adapter = SimpleNamespace()
    item.async_refresh = AsyncMock()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            "custom_components.smart_house_heating_nordic_fire.coordinator.SafeController",
            lambda *args, **kwargs: SimpleNamespace(async_recover=AsyncMock()),
        )
        await HeatingCoordinator.async_initialize(item)
    assert item.hp_usage_factor == 1.0 and item.hp_learning_samples == 0
    item.learning_store.async_load = AsyncMock(
        return_value={"method": 2, "factor": 0.8, "samples": 30}
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            "custom_components.smart_house_heating_nordic_fire.coordinator.SafeController",
            lambda *args, **kwargs: SimpleNamespace(async_recover=AsyncMock()),
        )
        await HeatingCoordinator.async_initialize(item)
    assert item.hp_usage_factor == 0.8 and item.hp_learning_samples == 30
