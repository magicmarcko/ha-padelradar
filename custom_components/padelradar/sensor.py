"""Sensor platform for PadelRadar."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PadelRadarConfigEntry
from .const import CONF_BASE_URL, DEFAULT_BASE_URL, DOMAIN
from .coordinator import PadelRadarCoordinator


def _device_info(entry: PadelRadarConfigEntry) -> DeviceInfo:
    base_url = str(entry.data.get(CONF_BASE_URL, DEFAULT_BASE_URL)).rstrip("/")
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="PadelRadar",
        model="Open Match Monitor (Bookaball + Playtomic)",
        configuration_url=f"{base_url}/de/dashboard",
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PadelRadarConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up PadelRadar sensor entities."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        [
            PadelRadarMatchingMatchesSensor(coordinator, entry),
            PadelRadarNearbyClubsSensor(coordinator, entry),
            PadelRadarTotalMatchesSensor(coordinator, entry),
        ]
    )


class PadelRadarMatchingMatchesSensor(
    CoordinatorEntity[PadelRadarCoordinator], SensorEntity
):
    """Sensor reporting the count and details of matching open matches."""

    _attr_has_entity_name = True
    _attr_translation_key = "matching_open_matches"
    _attr_icon = "mdi:tennis"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, coordinator: PadelRadarCoordinator, entry: PadelRadarConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_matching_open_matches"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self) -> int:
        if self.coordinator.data is None:
            return 0
        return len(self.coordinator.data.matching_matches)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if data is None:
            return {}
        matches = data.matching_matches
        next_match = matches[0] if matches else None
        return {
            "matches": [m.to_attribute_dict() for m in matches],
            "next_match": (
                f"[{next_match.provider_label}] {next_match.local_date_label_de}, "
                f"{next_match.local_time_range_label} ({next_match.location_name})"
                if next_match
                else None
            ),
            "next_match_url": next_match.join_url if next_match else None,
            "player_level": data.player_level,
            "distance_filter": data.distance_filter_summary,
            "schedule_summary": data.schedule_summary,
            "last_checked": data.last_checked.isoformat(),
        }


class PadelRadarNearbyClubsSensor(
    CoordinatorEntity[PadelRadarCoordinator], SensorEntity
):
    """Sensor showing nearby padel clubs matching the configured radius / driving time."""

    _attr_has_entity_name = True
    _attr_translation_key = "nearby_clubs"
    _attr_icon = "mdi:map-marker-radius"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, coordinator: PadelRadarCoordinator, entry: PadelRadarConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_nearby_clubs"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self) -> int:
        if self.coordinator.data is None:
            return 0
        return len(self.coordinator.data.nearby_clubs)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if data is None:
            return {}
        return {
            "clubs": data.nearby_clubs,
            "distance_filter": data.distance_filter_summary,
        }


class PadelRadarTotalMatchesSensor(
    CoordinatorEntity[PadelRadarCoordinator], SensorEntity
):
    """Diagnostic sensor showing total open matches before time/level/distance filters."""

    _attr_has_entity_name = True
    _attr_translation_key = "total_open_matches"
    _attr_icon = "mdi:calendar-search"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, coordinator: PadelRadarCoordinator, entry: PadelRadarConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_total_open_matches"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self) -> int:
        if self.coordinator.data is None:
            return 0
        return self.coordinator.data.total_open_matches
