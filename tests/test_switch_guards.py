"""Switch margin, pellet minimum cycle, pellet wait alert and cost accounting."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.smart_house_heating_nordic_fire.config_flow import validate_config
from custom_components.smart_house_heating_nordic_fire.coordinator import (
    HeatingCoordinator,
    desired_temperature_entity,
)
from custom_components.smart_house_heating_nordic_fire.nordic_fire import (
    InterlockAction,
    InterlockDecision,
)

HP, PELLET = "climate.airco", "climate.pelletkachel"
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def coordinator(**options):
    item = object.__new__(HeatingCoordinator)
    item.options = {
        "switch_margin_percent": 10,
        "pellet_min_cycle_seconds": 3600,
        "pellet_status_entity_id": "sensor.pelletkachel_status",
        "pellet_off_wait_alert_minutes": 45,
        "name": "Woonkamer",
        **options,
    }
    item.settings = SimpleNamespace(
        heat_pump=SimpleNamespace(climate_entity_id=HP),
        boiler=SimpleNamespace(climate_entity_id=PELLET),
    )
    item._guard_selection = None
    item._pellet_changed_at = None
    item.switch_guard = None
    item._pellet_wait_since = None
    item._pellet_wait_notified = False
    item.entry = SimpleNamespace(entry_id="abc")
    item.hass = SimpleNamespace()
    return item


def slot(hp, gas):
    return SimpleNamespace(hp_hourly_cost=hp, gas_hourly_cost=gas)


def guard(item, selected, at, hp=0.30, gas=0.20):
    with patch.object(
        HeatingCoordinator, "mapped_entities", new=property(lambda self: [HP, PELLET])
    ):
        return item._apply_switch_guards(slot(hp, gas), selected, PELLET, at)


def test_first_selection_is_never_held():
    item = coordinator()
    assert guard(item, [PELLET], NOW) == [PELLET]
    assert item.switch_guard is None


def test_small_cost_difference_keeps_current_source():
    item = coordinator(pellet_min_cycle_seconds=0)
    guard(item, [PELLET], NOW)
    # The heat pump is only 5% cheaper: keep the pellet stove.
    assert guard(item, [HP], NOW + timedelta(hours=2), hp=0.19, gas=0.20) == [PELLET]
    assert item.switch_guard == "switch_margin"
    # 25% cheaper: switch.
    assert guard(item, [HP], NOW + timedelta(hours=3), hp=0.15, gas=0.20) == [HP]
    assert item.switch_guard is None


def test_pellet_keeps_its_state_for_the_minimum_cycle():
    item = coordinator(switch_margin_percent=0)
    guard(item, [HP], NOW)
    assert guard(item, [PELLET], NOW + timedelta(minutes=5)) == [PELLET]  # Unknown history.
    # Started 10 minutes ago: a much cheaper heat pump must still wait.
    assert guard(item, [HP], NOW + timedelta(minutes=15), hp=0.05) == [PELLET]
    assert item.switch_guard == "pellet_min_cycle"
    assert guard(item, [HP], NOW + timedelta(minutes=66), hp=0.05) == [HP]
    # Stopped just now: it may not be restarted within the cycle time either.
    assert guard(item, [PELLET], NOW + timedelta(minutes=70), hp=0.50) == [HP]
    assert item.switch_guard == "pellet_min_cycle"


def test_guards_never_hold_an_empty_selection():
    item = coordinator()
    guard(item, [], NOW)
    assert guard(item, [HP], NOW + timedelta(minutes=1), hp=0.199, gas=0.2) == [HP]


def decision(action):
    return InterlockDecision(action, False, False, "waiting_for_pellet_off_shutting_down")


def test_pellet_wait_alert_is_created_once_and_dismissed():
    item = coordinator()
    with patch(
        "custom_components.smart_house_heating_nordic_fire.coordinator.persistent_notification"
    ) as notification:
        item._track_pellet_wait(decision(InterlockAction.WAIT_FOR_PELLET_OFF), NOW)
        item._track_pellet_wait(
            decision(InterlockAction.WAIT_FOR_PELLET_OFF), NOW + timedelta(minutes=44)
        )
        notification.async_create.assert_not_called()
        item._track_pellet_wait(
            decision(InterlockAction.WAIT_FOR_PELLET_OFF), NOW + timedelta(minutes=46)
        )
        item._track_pellet_wait(
            decision(InterlockAction.WAIT_FOR_PELLET_OFF), NOW + timedelta(minutes=50)
        )
        assert notification.async_create.call_count == 1
        item._track_pellet_wait(decision(InterlockAction.NORMAL), NOW + timedelta(minutes=55))
        notification.async_dismiss.assert_called_once()
        assert item._pellet_wait_since is None


@pytest.mark.asyncio
async def test_pellet_work_status_counts_as_active_for_costs_and_bags():
    now = datetime(2026, 12, 12, 12, 1, tzinfo=UTC)
    item = object.__new__(HeatingCoordinator)
    item._cost_last_at = now - timedelta(minutes=1)
    item.plan = None
    item.last_advice = SimpleNamespace(
        slots=(
            SimpleNamespace(
                start=now - timedelta(minutes=30),
                end=now + timedelta(minutes=30),
                hp_hourly_cost=0.30,
                gas_hourly_cost=0.60,
            ),
        )
    )
    item.settings = SimpleNamespace(
        timezone="Europe/Amsterdam",
        sources=(SimpleNamespace(kind="gas", climate_entity_id=PELLET),),
    )
    item.options = {"pellet_status_entity_id": "sensor.pelletkachel_status"}
    item._pellet_bag_price = 6.0
    states = {
        PELLET: SimpleNamespace(state="heat", attributes={"hvac_action": "idle"}),
        "sensor.pelletkachel_status": SimpleNamespace(state="WORK", attributes={}),
    }
    item.hass = SimpleNamespace(states=SimpleNamespace(get=states.get))
    item.cost_history = []
    item.cost_store = SimpleNamespace(async_save=AsyncMock())

    await HeatingCoordinator._record_daily_cost(item, now)

    record = item.cost_history[0]
    assert record["sources"]["gas"] == pytest.approx(0.01)
    assert record["pellet_bags"] == pytest.approx(0.01 / 6.0, abs=1e-4)


def test_desired_temperature_helper_is_configurable_and_can_be_disabled():
    assert desired_temperature_entity(SimpleNamespace(options={})) is None
    assert (
        desired_temperature_entity(
            SimpleNamespace(options={"desired_temperature_entity_id": "input_number.doel"})
        )
        == "input_number.doel"
    )
    assert (
        desired_temperature_entity(SimpleNamespace(options={"desired_temperature_entity_id": ""}))
        is None
    )


BASE = {"price_source": "energyzero"}


def test_new_options_have_backwards_compatible_defaults():
    data = validate_config(BASE)
    assert data["desired_temperature_entity_id"] == "input_number.gewenste_kamertemperatuur"
    assert data["switch_margin_percent"] == 10.0
    assert data["pellet_min_cycle_seconds"] == 3600


@pytest.mark.parametrize(
    "override",
    [
        {"desired_temperature_entity_id": "light.kamer"},
        {"switch_margin_percent": 80},
        {"pellet_bag_weight_kg": 0},
        {"pellet_energy_kwh_per_kg": 9},
        {"pellet_min_cycle_seconds": -1},
        {"pellet_off_wait_alert_minutes": 1},
    ],
)
def test_new_options_are_validated(override):
    with pytest.raises(ValueError):
        validate_config({**BASE, **override})


def test_disabled_desired_helper_is_accepted():
    assert (
        validate_config({**BASE, "desired_temperature_entity_id": ""})[
            "desired_temperature_entity_id"
        ]
        == ""
    )


def stock_coordinator(stock, threshold=3):
    item = coordinator(pellet_bags_low_threshold=threshold)
    item.pellet_stock = stock
    item._stock_low_notified = False
    item.stock_store = SimpleNamespace(async_save=AsyncMock())
    item.cost_history = []
    item.settings = SimpleNamespace(timezone="Europe/Amsterdam")
    item.hass = SimpleNamespace(config=SimpleNamespace(language="nl"))
    item._publish_plan = lambda: None
    return item


@pytest.mark.asyncio
async def test_low_pellet_stock_notifies_once_and_rearms_after_restock():
    item = stock_coordinator(5.0)
    with patch(
        "custom_components.smart_house_heating_nordic_fire.coordinator.persistent_notification"
    ) as notification:
        await item._async_stock_changed()
        notification.async_create.assert_not_called()
        item.pellet_stock = 2.5
        await item._async_stock_changed()
        await item._async_stock_changed()
        assert notification.async_create.call_count == 1
        assert notification.async_create.call_args.kwargs["title"] == "Pellets bijna op"
        await item.async_set_pellet_stock(10)
        notification.async_dismiss.assert_called_once()
        assert item._stock_low_notified is False
    item.stock_store.async_save.assert_awaited_with({"bags": 10.0, "low_notified": False})


@pytest.mark.asyncio
async def test_zero_threshold_disables_the_low_stock_alert():
    item = stock_coordinator(0.0, threshold=0)
    with patch(
        "custom_components.smart_house_heating_nordic_fire.coordinator.persistent_notification"
    ) as notification:
        await item._async_stock_changed()
        notification.async_create.assert_not_called()


@pytest.mark.asyncio
async def test_invalid_stock_is_rejected():
    from homeassistant.exceptions import HomeAssistantError

    item = stock_coordinator(None)
    with pytest.raises(HomeAssistantError):
        await item.async_set_pellet_stock(-1)


def test_days_left_uses_the_last_seven_days_of_use():
    item = stock_coordinator(7.0)
    now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    item.cost_history = [
        {"date": f"2026-12-{day:02d}", "pellet_bags": 1.0} for day in range(12, 19)
    ] + [{"date": "2026-12-19", "pellet_bags": 5.0}]  # Today is incomplete; ignored.
    assert item.pellet_days_left(now) == 7.0
    item.pellet_stock = None
    assert item.pellet_days_left(now) is None


@pytest.mark.asyncio
async def test_burned_bags_are_subtracted_from_the_stock():
    now = datetime(2026, 12, 12, 12, 1, tzinfo=UTC)
    item = stock_coordinator(4.0)
    item._cost_last_at = now - timedelta(minutes=1)
    item.plan = None
    item.last_advice = SimpleNamespace(
        slots=(
            SimpleNamespace(
                start=now - timedelta(minutes=30),
                end=now + timedelta(minutes=30),
                hp_hourly_cost=0.30,
                gas_hourly_cost=60.0,
            ),
        )
    )
    item.settings = SimpleNamespace(
        timezone="Europe/Amsterdam",
        sources=(SimpleNamespace(kind="gas", climate_entity_id=PELLET),),
    )
    item._pellet_bag_price = 6.0
    states = {
        PELLET: SimpleNamespace(state="heat", attributes={"hvac_action": "heating"}),
    }
    item.hass = SimpleNamespace(
        states=SimpleNamespace(get=states.get), config=SimpleNamespace(language="en")
    )
    item.cost_store = SimpleNamespace(async_save=AsyncMock())
    with patch(
        "custom_components.smart_house_heating_nordic_fire.coordinator.persistent_notification"
    ):
        await HeatingCoordinator._record_daily_cost(item, now)
    # One minute at EUR 60/h = EUR 1 = 1/6 bag.
    assert item.pellet_stock == pytest.approx(4.0 - 1 / 6)


@pytest.mark.parametrize(
    ("airco_state", "expected_hp"),
    [
        (SimpleNamespace(state="heat", attributes={}), 0.005),
        (SimpleNamespace(state="heat", attributes={"hvac_action": "heating"}), 0.005),
        (SimpleNamespace(state="heat", attributes={"hvac_action": "idle"}), 0.0),
        (SimpleNamespace(state="cool", attributes={}), 0.0),
    ],
)
@pytest.mark.asyncio
async def test_airco_counts_alongside_pellet_stove(airco_state, expected_hp):
    now = datetime(2026, 12, 12, 12, 1, tzinfo=UTC)
    item = object.__new__(HeatingCoordinator)
    item._cost_last_at = now - timedelta(minutes=1)
    item.plan = None
    item.last_advice = SimpleNamespace(
        slots=(
            SimpleNamespace(
                start=now - timedelta(minutes=30),
                end=now + timedelta(minutes=30),
                hp_hourly_cost=0.30,
                gas_hourly_cost=0.60,
            ),
        )
    )
    item.settings = SimpleNamespace(
        timezone="Europe/Amsterdam",
        sources=(
            SimpleNamespace(kind="hp", climate_entity_id="climate.airco"),
            SimpleNamespace(kind="gas", climate_entity_id=PELLET),
        ),
    )
    item.options = {"pellet_status_entity_id": "sensor.pelletkachel_status"}
    item._pellet_bag_price = 6.0
    states = {
        "climate.airco": airco_state,
        PELLET: SimpleNamespace(state="heat", attributes={}),
        "sensor.pelletkachel_status": SimpleNamespace(state="WORK", attributes={}),
    }
    item.hass = SimpleNamespace(states=SimpleNamespace(get=states.get))
    item.cost_history = []
    item.cost_store = SimpleNamespace(async_save=AsyncMock())

    await HeatingCoordinator._record_daily_cost(item, now)

    record = item.cost_history[0]
    assert record["sources"]["hp"] == pytest.approx(expected_hp)
    assert record["sources"]["gas"] == pytest.approx(0.01)
    assert set(item.cost_activity) == {"hp", "gas"}
