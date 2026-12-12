"""Regression tests for independent estimated cost accounting."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.smart_house_heating_nordic_fire.coordinator import HeatingCoordinator


@pytest.mark.asyncio
async def test_daily_costs_are_recorded_when_autonomous_control_is_not_armed():
    now = datetime(2026, 12, 12, 12, 1, tzinfo=UTC)
    slot = SimpleNamespace(
        start=now - timedelta(minutes=30),
        end=now + timedelta(minutes=30),
        hp_hourly_cost=0.30,
        gas_hourly_cost=0.50,
    )
    plan = SimpleNamespace(slots=(slot,))
    hp_state = SimpleNamespace(
        state="heat", attributes={"hvac_action": "heating"}
    )
    states = {"climate.airco": hp_state}
    coordinator = object.__new__(HeatingCoordinator)
    coordinator._cost_last_at = now - timedelta(minutes=1)
    coordinator.plan = None
    coordinator.last_advice = plan
    coordinator.settings = SimpleNamespace(
        timezone="Europe/Amsterdam",
        sources=(SimpleNamespace(kind="hp", climate_entity_id="climate.airco"),),
    )
    coordinator.options = {}
    coordinator.hass = SimpleNamespace(
        states=SimpleNamespace(get=lambda entity_id: states.get(entity_id))
    )
    coordinator.cost_history = []
    coordinator.cost_store = SimpleNamespace(async_save=AsyncMock())

    await HeatingCoordinator._record_daily_cost(coordinator, now)

    assert len(coordinator.cost_history) == 1
    record = coordinator.cost_history[0]
    assert record["sources"]["hp"] == pytest.approx(0.005)
    assert record["total_eur"] == pytest.approx(0.005)
    coordinator.cost_store.async_save.assert_awaited_once_with(coordinator.cost_history)
