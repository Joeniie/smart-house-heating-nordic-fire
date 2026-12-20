"""Pellet stock: entered by the user, counted down by estimated use."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import hp_energy_entity


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    entities = []
    if coordinator.options.get("pellet_status_entity_id"):
        entities.append(PelletStockNumber(coordinator))
    if hp_energy_entity(coordinator):
        entities.append(HpUsageCorrectionNumber(coordinator))
    if entities:
        async_add_entities(entities)


class PelletStockNumber(CoordinatorEntity, NumberEntity):
    """Bags on hand; set it after buying, the integration subtracts burned bags."""

    _attr_has_entity_name = True
    _attr_name = "Pellet bags in stock"
    _attr_icon = "mdi:sack"
    _attr_native_min_value = 0
    _attr_native_max_value = 1000
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = "bags"
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_pellet_stock"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)}, name=coordinator.options["name"]
        )

    @property
    def native_value(self):
        stock = self.coordinator.pellet_stock
        return round(stock, 2) if stock is not None else None

    @property
    def extra_state_attributes(self):
        return {
            "estimated_days_left": self.coordinator.pellet_days_left(),
            "low_threshold": self.coordinator.options.get("pellet_bags_low_threshold", 3),
            "basis": "estimated from heat delivered; correct it after counting the bags",
        }

    async def async_set_native_value(self, value):
        await self.coordinator.async_set_pellet_stock(value)


class HpUsageCorrectionNumber(CoordinatorEntity, NumberEntity):
    """Learned airco electricity use as a percentage of the model; 100 = as modelled."""

    _attr_has_entity_name = True
    _attr_name = "Air conditioning usage correction"
    _attr_icon = "mdi:school"
    _attr_native_min_value = 50
    _attr_native_max_value = 200
    _attr_native_step = 1
    _attr_native_unit_of_measurement = "%"
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_hp_usage_correction"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)}, name=coordinator.options["name"]
        )

    @property
    def native_value(self):
        return round(self.coordinator.hp_usage_factor * 100, 1)

    @property
    def extra_state_attributes(self):
        return {
            "learning_enabled": self.coordinator.options.get("hp_learning_enabled", True),
            "learned_hours": self.coordinator.hp_learning_samples,
            "last_learned": self.coordinator.hp_learning_updated_at,
            "energy_sensor": hp_energy_entity(self.coordinator),
            "basis": "metered / modelled airco electricity in hours without the pellet stove",
        }

    async def async_set_native_value(self, value):
        await self.coordinator.async_set_hp_usage_factor(value)
