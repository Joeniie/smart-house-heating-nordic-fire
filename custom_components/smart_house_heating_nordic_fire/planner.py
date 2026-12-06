"""Pellet-aware heat-source cost decision helpers.

The upstream planner models a gas boiler. This module provides the equivalent
comparison for a pellet stove without pretending pellet prices are gas tariffs.
It is intentionally side-effect free; appliance switching belongs to the
controller and must pass through the pellet interlock.
"""
from __future__ import annotations

from dataclasses import dataclass

from .fuel_cost import PelletFuel, heat_pump_cost_per_useful_kwh


@dataclass(frozen=True, slots=True)
class PelletPlan:
    """Cost comparison for one planning interval, in EUR per useful kWh."""

    pellet_cost_per_kwh: float
    heat_pump_cost_per_kwh: float | None
    selected_source: str


def compute_pellet_plan(
    electricity_price_eur_per_kwh: float | None,
    cop: float | None,
    pellet: PelletFuel | None = None,
) -> PelletPlan:
    """Choose the cheaper source; missing/invalid HP data fails safe to pellets.

    Pellet is selected on an exact cost tie to avoid unnecessary source changes.
    The returned decision is advisory and does not issue Home Assistant commands.
    """
    fuel = pellet or PelletFuel()
    pellet_cost = fuel.cost_per_useful_kwh

    if electricity_price_eur_per_kwh is None or cop is None:
        return PelletPlan(pellet_cost, None, "pellet")

    hp_cost = heat_pump_cost_per_useful_kwh(
        electricity_price_eur_per_kwh, cop
    )
    selected = "pellet" if pellet_cost <= hp_cost else "heat_pump"
    return PelletPlan(pellet_cost, hp_cost, selected)
