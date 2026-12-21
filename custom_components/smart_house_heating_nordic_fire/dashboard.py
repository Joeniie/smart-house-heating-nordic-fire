"""Read-only, versioned data for the planning card and its advanced metrics.

No device actions are available from this module. Only explicitly selected
profile values and current calculation inputs are exposed to the frontend.
"""

from __future__ import annotations

import math
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .fuel_cost import PelletFuel
from .input_validation import mapping_report
from .planner import PlanSlot


def serializable(value: Any) -> Any:
    """Keep the frontend contract JSON-safe without serializing runtime objects."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: serializable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [serializable(item) for item in value]
    return value


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except ValueError, TypeError, OverflowError:
        return None
    return result if math.isfinite(result) else None


def _known_timestamp(value: datetime) -> datetime | None:
    """The coordinator's year-one sentinel is not a real provider update."""
    return value if value.year >= 1970 else None


def switch_moments(slots: tuple[PlanSlot, ...]) -> list[dict[str, Any]]:
    """Explain consecutive recommendation changes without inventing a trend."""
    moments = []
    for previous, current in zip(slots, slots[1:], strict=False):
        if previous.strategy == current.strategy or previous.end != current.start:
            continue
        if current.strategy == "hybrid":
            reason = "capacity_support"
        elif current.strategy == "gas":
            hp_cost, gas_cost = _number(current.hp_hourly_cost), _number(current.gas_hourly_cost)
            reason = (
                "cost_tie"
                if hp_cost is not None
                and gas_cost is not None
                and math.isclose(hp_cost, gas_cost, abs_tol=1e-9)
                else "gas_cheaper"
            )
        else:
            reason = "hp_cheaper"
        before, after = _number(previous.electricity_price), _number(current.electricity_price)
        trend = "unknown"
        if before is not None and after is not None:
            trend = (
                "unchanged"
                if math.isclose(before, after, abs_tol=1e-9)
                else ("rising" if after > before else "falling")
            )
        moments.append(
            {
                "at": current.start.isoformat(),
                "from": previous.strategy,
                "to": current.strategy,
                "reason_key": reason,
                "reason": reason,
                "electricity_trend": trend,
                "previous_electricity_price": before,
                "electricity_price": current.electricity_price,
                "gas_price": current.gas_price,
                "outside_temperature": current.outside_temperature,
                "cop": current.cop,
                "hp_heat_price": current.hp_heat_price,
                "gas_heat_price": current.gas_heat_price,
                "heat_demand_kw": current.heat_demand_kw,
                "hp_hourly_cost": current.hp_hourly_cost,
                "gas_hourly_cost": current.gas_hourly_cost,
                "capacity_limited": current.capacity_limited,
                "gas_estimated": current.gas_estimated,
                "target_temperature": current.target_temperature,
            }
        )
    return moments


def _linked_entity(coordinator, domain: str, suffix: str) -> str | None:
    """Resolve existing registry identities; never guess an entity identifier."""
    registry = coordinator.hass.data.get(er.DATA_REGISTRY)
    if registry is None:
        return None
    try:
        return registry.async_get_entity_id(
            domain, DOMAIN, f"{coordinator.entry.entry_id}_{suffix}"
        )
    except RuntimeError:
        # A dashboard attribute may be read while HA is starting its registry.
        return None


def _profiles(coordinator) -> dict[str, dict[str, Any]]:
    settings, options = coordinator.settings, coordinator.options
    result = {}
    for key, prefix, source, default_name in (
        ("hp", "heat_pump", settings.heat_pump, "Heat pump (Airco)"),
        ("gas", "boiler", settings.boiler, "Nordic Fire pellet stove"),
    ):
        profile = {
            "enabled": source is not None,
            "name": source.name if source else options.get(f"{prefix}_name", default_name),
            "model": source.model if source else options.get(f"{prefix}_model", ""),
        }
        if key == "hp":
            profile.update(
                capacity_kw=source.capacity_kw
                if source
                else _number(options.get("heat_pump_capacity_kw")),
                cop_correction=source.cop_correction
                if source
                else _number(options.get("cop_correction")),
            )
        else:
            profile["efficiency"] = (
                source.efficiency if source else _number(options.get("boiler_efficiency"))
            )
        result[key] = profile
    return result


def build_dashboard_attributes(coordinator, *, now: datetime | None = None) -> dict[str, Any]:
    """Build a whitelist of inputs, provenance and explanatory plan data.

    The current plan expires at its current hour boundary or at either data
    freshness deadline. An old cached plan cannot keep its current values after
    HA pauses or the integration misses an update. Profiles remain inspectable.
    """
    now = now or datetime.now(UTC)
    if now.utcoffset() is None:
        raise ValueError("Dashboard timestamps must include a timezone")
    settings, options, forecast, plan = (
        coordinator.settings,
        coordinator.options,
        coordinator.forecast,
        coordinator.plan,
    )
    max_age = timedelta(minutes=settings.max_data_age_minutes)
    valid_until = min(forecast.prices_fetched_at + max_age, forecast.weather_fetched_at + max_age)
    original_slots = plan.slots if plan else ()
    if original_slots:
        valid_until = min(valid_until, original_slots[0].end)
    valid = bool(
        original_slots
        and original_slots[0].start <= now < original_slots[0].end
        and now <= valid_until
        and forecast.prices_fetched_at <= now + timedelta(minutes=5)
        and forecast.weather_fetched_at <= now + timedelta(minutes=5)
    )
    slots = original_slots if valid else ()
    current = slots[0] if slots else None
    status = plan.status if plan else "missing_data"
    if original_slots and not valid:
        status = "stale_plan"
    profiles = _profiles(coordinator)
    inputs = getattr(coordinator, "planning_inputs", None)
    if isinstance(inputs, dict) and plan and inputs.get("generated_at") == plan.generated_at:
        inside = inputs["inside_temperature"]
        indoor_updated = inputs["reported_at"]
        inside_origin = inputs["origin"]
        inside_detail = {
            "live": "indoor_sensor",
            "measured": "indoor_sensor",
            "input": "advisory_temperature",
            "estimated": "indoor_sensor_stale",
        }[inside_origin]
    else:
        # Legacy runtime objects/tests without a calculation snapshot retain
        # the previous read-only behavior; current coordinators always capture it.
        inside, indoor_updated = coordinator.indoor()
        inside_origin, inside_detail = "live", "indoor_sensor"
        if inside is None:
            inside = _number(options.get("inside_temperature"))
            inside_origin, inside_detail = "input", "advisory_temperature"
        elif indoor_updated is not None and (now - indoor_updated).total_seconds() < -5:
            inside_origin, inside_detail = "estimated", "indoor_sensor_future_timestamp"
    if current is None:
        inside, inside_origin = None, "unavailable"

    def value(key):
        return getattr(current, key) if current else None

    metrics: list[dict[str, Any]] = []

    def metric(key, metric_value, unit, origin, section="current_inputs", detail=None):
        record = {
            "key": key,
            "value": metric_value,
            "unit": unit,
            "origin": origin if metric_value is not None else "unavailable",
            "section": section,
        }
        if detail:
            record["detail"] = detail
        metrics.append(record)

    metric(
        "electricity_price",
        value("electricity_price"),
        "EUR/kWh",
        "live",
        detail="all_in_electricity",
    )
    pellet_mode = bool(options.get("pellet_status_entity_id") and settings.boiler)
    if not pellet_mode:
        metric(
            "gas_price",
            value("gas_price"),
            "EUR/m³",
            "estimated" if current and current.gas_estimated else "live",
            detail="gas_tariff_carried" if current and current.gas_estimated else "all_in_gas",
        )
    metric(
        "outside_temperature",
        value("outside_temperature"),
        "°C",
        "estimated",
        detail="weather_forecast",
    )
    metric("inside_temperature", inside, "°C", inside_origin, detail=inside_detail)
    metric(
        "target_temperature", value("target_temperature"), "°C", "input", detail="scheduled_target"
    )
    metric("plan_coverage_hours", len(slots), "h", "calculated")
    for key, unit in (
        ("cop", None),
        ("heat_demand_kw", "kW"),
        ("hp_heat_price", "EUR/kWh heat"),
        ("gas_heat_price", "EUR/kWh heat"),
        ("hp_hourly_cost", "EUR/h"),
        ("gas_hourly_cost", "EUR/h"),
    ):
        metric(key, value(key), unit, "calculated")
    gas_heat_price, cop, electricity = (
        value("gas_heat_price"),
        value("cop"),
        value("electricity_price"),
    )
    metric(
        "break_even_electricity_price",
        gas_heat_price * cop if gas_heat_price is not None and cop is not None else None,
        "EUR/kWh",
        "calculated",
    )
    metric(
        "break_even_cop",
        electricity / gas_heat_price
        if electricity is not None and gas_heat_price is not None and gas_heat_price > 0
        else None,
        None,
        "calculated",
    )

    profile_section = "source_profiles"
    for key, metric_value, unit in (
        ("room_area_m2", settings.room_area_m2, "m²"),
        ("heat_pump_enabled", profiles["hp"]["enabled"], None),
        ("heat_pump_model", profiles["hp"]["model"], None),
        ("heat_pump_capacity_kw", profiles["hp"]["capacity_kw"], "kW"),
        ("cop_correction", profiles["hp"]["cop_correction"], "%"),
        ("boiler_enabled", profiles["gas"]["enabled"], None),
        ("boiler_model", profiles["gas"]["model"], None),
        (
            "boiler_efficiency",
            profiles["gas"]["efficiency"] * 100
            if profiles["gas"]["efficiency"] is not None
            else None,
            "%",
        ),
    ):
        metric(key, metric_value, unit, "profile", profile_section)
    if pellet_mode:
        fuel = PelletFuel.from_options(options)
        metric(
            "pellet_bag_price_eur",
            fuel.price_per_bag_eur,
            f"EUR/{fuel.bag_weight_kg:g} kg",
            "profile",
            profile_section,
        )
        metric("pellet_energy_kwh_kg", fuel.energy_kwh_per_kg, "kWh/kg", "profile", profile_section)
        metric(
            "pellet_cost_per_kwh",
            fuel.cost_per_useful_kwh,
            "EUR/kWh",
            "calculated",
            profile_section,
        )
    else:
        metric(
            "gas_energy_kwh_m3",
            settings.gas_energy_kwh_m3,
            "kWh/m³",
            "profile",
            profile_section,
        )
    metric(
        "heat_loss_w_m2",
        settings.heat_loss_w_m2,
        "W/m²",
        "input",
        "assumptions",
        "heat_loss_reference_20c",
    )
    metric(
        "weather_location",
        {
            "provider": options.get("weather_entity_id") or "Open-Meteo",
            "latitude": settings.latitude,
            "longitude": settings.longitude,
        },
        None,
        "profile",
        profile_section,
    )
    for key, metric_value, unit in (
        ("electricity_surcharge", settings.electricity_surcharge, "EUR/kWh"),
        ("min_temperature", settings.min_temperature, "°C"),
        ("max_temperature", settings.max_temperature, "°C"),
        ("setback_temperature", settings.setback_temperature, "°C"),
        ("max_data_age_minutes", settings.max_data_age_minutes, "min"),
        ("indoor_max_age_seconds", options["indoor_max_age_seconds"], "s"),
        ("min_dwell_seconds", options["min_dwell_seconds"], "s"),
    ):
        metric(key, metric_value, unit, "input", "assumptions")
    if not pellet_mode:
        metric("gas_surcharge", settings.gas_surcharge, "EUR/m³", "input", "assumptions")
        metric("max_gas_carry_hours", settings.max_gas_carry_hours, "h", "input", "assumptions")
    metric(
        "prices_updated_at",
        _known_timestamp(forecast.prices_fetched_at),
        None,
        "live",
        "assumptions",
    )
    metric(
        "weather_updated_at",
        _known_timestamp(forecast.weather_fetched_at),
        None,
        "live",
        "assumptions",
    )

    validation = mapping_report(coordinator.hass, options, now, suggestions=False)
    readiness = coordinator.readiness(now)
    moments = switch_moments(slots)
    controller = coordinator.controller
    return serializable(
        {
            "schema_version": 1,
            "history": getattr(coordinator, "history", []),
            "daily_costs": getattr(coordinator, "cost_history", [])[-30:],
            "daily_cost_estimate": next(
                (
                    item
                    for item in getattr(coordinator, "cost_history", [])
                    if item.get("date")
                    == now.astimezone(ZoneInfo(settings.timezone)).date().isoformat()
                ),
                None,
            ),
            "advisory_slots": [
                asdict(slot) for slot in getattr(coordinator, "last_advice", None).slots
            ]
            if getattr(coordinator, "last_advice", None)
            else [],
            "advisory_generated_at": getattr(coordinator, "last_advice", None).generated_at
            if getattr(coordinator, "last_advice", None)
            else None,
            "advisory_metrics": _cached_metrics(coordinator, metrics, now),
            "zone_name": options["name"],
            "settings": {
                key: options[key]
                for key in (
                    "name",
                    "control_mode",
                    "autonomous_confirmed",
                    "temperature_timeout_action",
                    "heat_pump_enabled",
                    "heat_pump_name",
                    "heat_pump_model",
                    "heat_pump_entity_id",
                    "heat_pump_capacity_kw",
                    "cop_correction",
                    "boiler_enabled",
                    "boiler_name",
                    "boiler_model",
                    "boiler_entity_id",
                    "pellet_status_entity_id",
                    "pellet_bag_price_eur",
                    "pellet_bag_weight_kg",
                    "pellet_energy_kwh_per_kg",
                    "desired_temperature_entity_id",
                    "switch_margin_percent",
                    "pellet_min_cycle_seconds",
                    "pellet_off_wait_alert_minutes",
                    "boiler_efficiency",
                    "electricity_price_entity_id",
                    "gas_price_entity_id",
                    "electricity_surcharge",
                    "gas_surcharge",
                    "target_temperature",
                    "setback_temperature",
                    "room_area_m2",
                    "timezone",
                    "schedule",
                    "min_temperature",
                    "max_temperature",
                    "indoor_max_age_seconds",
                    "min_dwell_seconds",
                )
                if key in options
            },
            "timezone": settings.timezone,
            "status": status,
            "generated_at": plan.generated_at if plan else None,
            "data_valid_until": _known_timestamp(valid_until),
            "max_data_age_minutes": settings.max_data_age_minutes,
            "price_source": options["price_source"],
            "source_names": {source.kind: source.name for source in settings.sources},
            "source_profiles": profiles,
            "pellet_mode": pellet_mode,
            "pellet_stock": {
                "bags": getattr(coordinator, "pellet_stock", None),
                "low_threshold": options.get("pellet_bags_low_threshold", 3),
                "bag_price_eur": getattr(coordinator, "_pellet_bag_price", None)
                or options.get("pellet_bag_price_eur"),
                "days_left": coordinator.pellet_days_left(now)
                if hasattr(coordinator, "pellet_days_left")
                else None,
            }
            if pellet_mode
            else None,
            "hp_learning": {
                "energy_entity_id": options.get("hp_energy_entity_id") or None,
                "enabled": options.get("hp_learning_enabled", True),
                "factor": getattr(coordinator, "hp_usage_factor", 1.0),
                "learned_hours": getattr(coordinator, "hp_learning_samples", 0),
                "hours_needed": 24,
            }
            if settings.heat_pump and options.get("hp_energy_entity_id")
            else None,
            "current_inputs": {
                "inside_temperature": inside,
                "inside_origin": inside_origin,
                "target_temperature": value("target_temperature"),
                "electricity_price": value("electricity_price"),
                "gas_price": value("gas_price"),
                "outside_temperature": value("outside_temperature"),
                "indoor_updated_at": indoor_updated,
            },
            "inside_temperature": inside,
            "data_timestamps": {
                "prices": _known_timestamp(forecast.prices_fetched_at),
                "weather": _known_timestamp(forecast.weather_fetched_at),
            },
            "advanced_metrics": metrics,
            "input_validation": validation,
            "control": {
                "entity_id": _linked_entity(coordinator, "switch", "automatic_control"),
                "status_entity_id": _linked_entity(coordinator, "sensor", "control_status"),
                "readiness": readiness,
                "mode": options.get("control_mode", "advice"),
                "autonomous_confirmed": options.get("autonomous_confirmed", False),
                "armed": controller.armed,
                "status": controller.reason,
                "switch_guard": getattr(coordinator, "switch_guard", None),
                "pellet_interlock": getattr(coordinator, "interlock_reason", None),
                "pellet_waiting_since": getattr(coordinator, "_pellet_wait_since", None),
                "recovery_pending": not controller.armed and controller.recovery_pending,
                "last_failure": getattr(controller, "last_failure", None),
                "last_error": getattr(controller, "last_error", None),
                "daily_write_guard": getattr(controller, "daily_write_status", {}),
                "config_entry_id": coordinator.entry.entry_id,
                "temperature_timeout_action": options.get("temperature_timeout_action", "turn_off"),
            },
            "slots": [asdict(slot) for slot in slots],
            "switches": moments,
            "next_switch": moments[0] if moments else None,
        }
    )


def _cached_metrics(coordinator, metrics, now):
    cached = getattr(coordinator, "last_advice", None)
    if not cached:
        return []
    slot = next((slot for slot in cached.slots if slot.start <= now < slot.end), None)
    if not slot:
        return []
    result = []
    for metric in metrics:
        metric = dict(metric)
        if metric["section"] == "current_inputs":
            metric["value"] = getattr(slot, metric["key"], None)
            if metric["key"] == "inside_temperature":
                metric["value"] = (getattr(coordinator, "last_advice_inputs", None) or {}).get(
                    "inside_temperature"
                )
            elif metric["key"] == "plan_coverage_hours":
                metric["value"] = sum(s.end > now for s in cached.slots)
            metric["origin"] = "estimated"
        result.append(metric)
    return result
