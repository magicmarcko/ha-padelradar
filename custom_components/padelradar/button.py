"""Button platform for manual refresh, test notifications, and resetting seen matches."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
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
    """Set up PadelRadar button entities."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        [
            PadelRadarRefreshButton(coordinator, entry),
            PadelRadarTestNotificationButton(coordinator, entry),
            PadelRadarResetSeenButton(coordinator, entry),
        ]
    )


class PadelRadarRefreshButton(
    CoordinatorEntity[PadelRadarCoordinator], ButtonEntity
):
    """Button to trigger an immediate check for open matches."""

    _attr_has_entity_name = True
    _attr_translation_key = "refresh"
    _attr_icon = "mdi:refresh"

    def __init__(
        self, coordinator: PadelRadarCoordinator, entry: PadelRadarConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_refresh"
        self._attr_device_info = _device_info(entry)

    async def async_press(self) -> None:
        await self.coordinator.async_request_refresh()


class PadelRadarTestNotificationButton(
    CoordinatorEntity[PadelRadarCoordinator], ButtonEntity
):
    """Button to send a test Push and/or Email notification."""

    _attr_has_entity_name = True
    _attr_translation_key = "test_notification"
    _attr_icon = "mdi:email-fast-outline"

    def __init__(
        self, coordinator: PadelRadarCoordinator, entry: PadelRadarConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_test_notification"
        self._attr_device_info = _device_info(entry)

    async def async_press(self) -> None:
        await self.coordinator.async_send_test_notification()


class PadelRadarResetSeenButton(
    CoordinatorEntity[PadelRadarCoordinator], ButtonEntity
):
    """Button to clear remembered seen matches and re-evaluate."""

    _attr_has_entity_name = True
    _attr_translation_key = "reset_seen"
    _attr_icon = "mdi:history"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, coordinator: PadelRadarCoordinator, entry: PadelRadarConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_reset_seen"
        self._attr_device_info = _device_info(entry)

    async def async_press(self) -> None:
        await self.coordinator.async_reset_seen()
