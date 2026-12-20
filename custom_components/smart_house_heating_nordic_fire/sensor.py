"""Price comparison, forward plan, and visible control status."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .dashboard import build_dashboard_attributes

SENSORS = {
    "electricity_price": ("Electricity price", "EUR/kWh"),
    "gas_price": ("Gas price", "EUR/m³"),
    "hp_heat_price": ("Heat pump (Airco) heat price", "EUR/kWh"),
    "gas_heat_price": ("Boiler heat price", "EUR/kWh"),
    "cop": ("Estimated COP", None),
    "heat_demand_kw": ("Estimated heat demand", "kW"),
    "outside_temperature": ("Forecast outdoor temperature", "°C"),
    "strategy": ("Recommended source", None),
    "plan_hours": ("Forward plan", "h"),
    "plan_status": ("Plan status", None),
    "control_readiness": ("Control readiness", None),
    "control_status": ("Control status", None),
    "next_switch": ("Next source change", None),
    "pellet_bags_today": ("Estimated pellet bags today", "bags"),
}
PELLET_ONLY = {"pellet_bags_today"}


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    pellet = bool(coordinator.options.get("pellet_status_entity_id"))
    async_add_entities(
        HeatingSensor(coordinator, key) for key in SENSORS if pellet or key not in PELLET_ONLY
    )


class HeatingSensor(CoordinatorEntity, SensorEntity):
    """The forward plan is an attribute, keeping the state short and useful."""

    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset(
        {
            "slots",
            "switches",
            "next_switch",
            "advanced_metrics",
            "source_profiles",
            "current_inputs",
            "control",
            "input_validation",
            "issues",
            "warnings",
            "devices",
            "data_timestamps",
        }
    )

    def __init__(self, coordinator, key):
        super().__init__(coordinator)
        self.key = key
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{key}"
        self._attr_name, self._attr_native_unit_of_measurement = SENSORS[key]
        if key == "gas_heat_price" and coordinator.options.get("pellet_status_entity_id"):
            self._attr_name = "Pellet stove heat price"
        if key == "pellet_bags_today":
            self._attr_icon = "mdi:sack"
            self._attr_suggested_display_precision = 2
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)},
            name=coordinator.options["name"],
        )

    @property
    def native_value(self):
        plan = self.coordinator.plan
        slots = plan.slots if plan else ()
        if self.key == "plan_hours":
            return len(slots)
        if self.key == "plan_status":
            return plan.status if plan else "missing_data"
        if self.key == "control_readiness":
            return "ready" if self.coordinator.readiness()["ready"] else "blocked"
        if self.key == "control_status":
            return self.coordinator.controller.reason
        if self.key == "pellet_bags_today":
            today = self.coordinator.today_costs()
            return round(float(today.get("pellet_bags", 0)), 3) if today else 0
        if self.key == "next_switch":
            return next(
                (
                    slot.start.isoformat()
                    for slot in slots[1:]
                    if slot.strategy != slots[0].strategy
                ),
                None,
            )
        if self.key == "strategy" and slots:
            if slots[0].strategy == "hybrid":
                return "Hybrid"
            source = (
                self.coordinator.settings.heat_pump
                if slots[0].strategy == "hp"
                else self.coordinator.settings.boiler
            )
            return source.name if source else None
        return getattr(slots[0], self.key) if slots else None

    @property
    def extra_state_attributes(self):
        if self.key == "plan_hours":
            return build_dashboard_attributes(self.coordinator)
        if self.key == "control_readiness":
            return self.coordinator.readiness()
        if self.key == "control_status":
            controller = self.coordinator.controller
            return {
                "armed": controller.armed,
                "recovery_pending": not controller.armed and controller.recovery_pending,
                "last_error": controller.last_error,
                "data_error": self.coordinator.last_error,
                "switch_guard": getattr(self.coordinator, "switch_guard", None),
                "pellet_interlock": getattr(self.coordinator, "interlock_reason", None),
                "pellet_waiting_since": getattr(self.coordinator, "_pellet_wait_since", None),
                "cost_activity": getattr(self.coordinator, "cost_activity", None),
            }
        return None
