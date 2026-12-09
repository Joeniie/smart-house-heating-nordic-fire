"""Daily estimated heating-cost accounting tests; no physical devices are used."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.smart_house_heating_nordic_fire.coordinator import HeatingCoordinator


@pytest.mark.asyncio
async def test_hybrid_cost_is_split_by_source_without_double_counting():
    start = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
    slot = SimpleNamespace(
        start=start - timedelta(hours=1),
        end=start + timedelta(hours=1),
        strategy="hybrid",
        heat_demand_kw=5.0,
        hp_heat_price=0.10,
        gas_heat_price=0.20,
        hp_hourly_cost=0.70,
        gas_hourly_cost=1.00,
    )
    coordinator = SimpleNamespace(
        _cost_last_at=start,
        controller=SimpleNamespace(armed=True),
        _source_producing_heat=lambda source, kind: True,
        plan=SimpleNamespace(slots=(slot,)),
        settings=SimpleNamespace(
            timezone="UTC", heat_pump=SimpleNamespace(capacity_kw=3.0), boiler=SimpleNamespace()
        ),
        cost_history=[],
        cost_store=SimpleNamespace(async_save=AsyncMock()),
    )
    await HeatingCoordinator._record_daily_cost(coordinator, start + timedelta(seconds=60))
    record = coordinator.cost_history[0]
    assert record["sources"]["hp"] == pytest.approx(0.005)
    assert record["sources"]["gas"] == pytest.approx(0.00667, abs=1e-5)
    assert record["total_eur"] == pytest.approx(0.01167, abs=1e-5)
    assert record["total_eur"] < 0.02
    coordinator.cost_store.async_save.assert_awaited_once()


@pytest.mark.asyncio
async def test_single_source_cost_is_prorated_for_elapsed_minute():
    start = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
    slot = SimpleNamespace(
        start=start - timedelta(hours=1),
        end=start + timedelta(hours=1),
        strategy="gas",
        heat_demand_kw=1.0,
        gas_heat_price=0.30,
        gas_hourly_cost=0.30,
    )
    coordinator = SimpleNamespace(
        _cost_last_at=start,
        controller=SimpleNamespace(armed=True),
        _source_producing_heat=lambda source, kind: True,
        plan=SimpleNamespace(slots=(slot,)),
        settings=SimpleNamespace(timezone="UTC", heat_pump=None, boiler=SimpleNamespace()),
        cost_history=[],
        cost_store=SimpleNamespace(async_save=AsyncMock()),
    )
    await HeatingCoordinator._record_daily_cost(coordinator, start + timedelta(seconds=60))
    assert coordinator.cost_history[0]["sources"]["gas"] == pytest.approx(0.005)
    assert coordinator.cost_history[0]["total_eur"] == pytest.approx(0.005)
