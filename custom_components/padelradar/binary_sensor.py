"""Binary sensor platform for PadelRadar."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PadelRadarConfigEntry
from .coordinator import PadelRadarCoordinator
from .sensor import _device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PadelRadarConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up PadelRadar binary sensor entities."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities([PadelRadarMatchAvailableBinarySensor(coordinator, entry)])


class PadelRadarMatchAvailableBinarySensor(
    CoordinatorEntity[PadelRadarCoordinator], BinarySensorEntity
):
    """Binary sensor that turns ON when at least one matching open match exists."""

    _attr_has_entity_name = True
    _attr_translation_key = "match_available"
    _attr_icon = "mdi:bell-ring"

    def __init__(
        self, coordinator: PadelRadarCoordinator, entry: PadelRadarConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_match_available"
        self._attr_device_info = _device_info(entry)

    @property
    def is_on(self) -> bool:
        if self.coordinator.data is None:
            return False
        return len(self.coordinator.data.matching_matches) > 0
