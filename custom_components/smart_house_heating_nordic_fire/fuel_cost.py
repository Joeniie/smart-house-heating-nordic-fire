"""Fuel cost calculations expressed as EUR per useful kWh of heat.

Pellets are intentionally not converted to a fictitious gas tariff. Their
purchase price, bag weight, calorific value and appliance efficiency are used
directly, so the result is comparable with an air-source heat pump's
 electricity price divided by its COP.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PelletFuel:
    """Pellet purchase and appliance parameters."""

    price_per_bag_eur: float = 6.50
    bag_weight_kg: float = 15.0
    energy_kwh_per_kg: float = 4.8
    efficiency: float = 0.90

    @classmethod
    def from_options(cls, options: dict) -> PelletFuel:
        """Build pellet fuel parameters from the integration options.

        The stove efficiency reuses the source profile's ``boiler_efficiency``
        option, so a single value describes the configured stove.
        """
        defaults = cls()
        return cls(
            price_per_bag_eur=options.get("pellet_bag_price_eur", defaults.price_per_bag_eur),
            bag_weight_kg=options.get("pellet_bag_weight_kg", defaults.bag_weight_kg),
            energy_kwh_per_kg=options.get("pellet_energy_kwh_per_kg", defaults.energy_kwh_per_kg),
            efficiency=options.get("boiler_efficiency", defaults.efficiency),
        )

    def __post_init__(self) -> None:
        values = (
            self.price_per_bag_eur,
            self.bag_weight_kg,
            self.energy_kwh_per_kg,
            self.efficiency,
        )
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in values
        ):
            raise ValueError("Pellet parameters must be finite numbers")
        if self.price_per_bag_eur <= 0:
            raise ValueError("Pellet bag price must be greater than zero")
        if self.bag_weight_kg <= 0:
            raise ValueError("Pellet bag weight must be greater than zero")
        if self.energy_kwh_per_kg <= 0:
            raise ValueError("Pellet energy content must be greater than zero")
        if not 0 < self.efficiency <= 1:
            raise ValueError("Pellet stove efficiency must be above zero and at most one")

    @property
    def useful_heat_kwh_per_bag(self) -> float:
        """Heat delivered to the room by one full bag, in kWh."""
        return self.bag_weight_kg * self.energy_kwh_per_kg * self.efficiency

    @property
    def cost_per_useful_kwh(self) -> float:
        """EUR per kWh of useful heat delivered by the pellet stove."""
        return self.price_per_bag_eur / self.useful_heat_kwh_per_bag


def heat_pump_cost_per_useful_kwh(
    electricity_price_eur_per_kwh: float,
    cop: float,
) -> float:
    """Convert electricity price and COP to EUR per useful kWh of heat."""
    for value, name in (
        (electricity_price_eur_per_kwh, "Electricity price"),
        (cop, "COP"),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError(f"{name} must be a finite number")
    if cop <= 0:
        raise ValueError("COP must be greater than zero")
    return electricity_price_eur_per_kwh / cop
