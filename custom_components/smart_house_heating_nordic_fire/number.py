"""Pellet stock: entered by the user, counted down by estimated use."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    if coordinator.options.get("pellet_status_entity_id"):
        async_add_entities([PelletStockNumber(coordinator)])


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
