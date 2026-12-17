"""Switch platform to pause or resume PadelRadar match notifications."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PadelRadarConfigEntry
from .coordinator import PadelRadarCoordinator
from .sensor import _device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PadelRadarConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up PadelRadar switch entities."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities([PadelRadarNotificationsSwitch(coordinator, entry)])


class PadelRadarNotificationsSwitch(
    CoordinatorEntity[PadelRadarCoordinator], SwitchEntity, RestoreEntity
):
    """Switch enabling or pausing automatic match notifications."""

    _attr_has_entity_name = True
    _attr_translation_key = "notifications_enabled"
    _attr_icon = "mdi:bell-check"

    def __init__(
        self, coordinator: PadelRadarCoordinator, entry: PadelRadarConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_notifications_enabled"
        self._attr_device_info = _device_info(entry)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None:
            self.coordinator.notifications_enabled = last_state.state != "off"

    @property
    def is_on(self) -> bool:
        return self.coordinator.notifications_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.coordinator.notifications_enabled = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.notifications_enabled = False
        self.async_write_ha_state()
