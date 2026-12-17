"""The PadelRadar Home Assistant integration."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .api import BookaballApiClient
from .const import (
    CONF_BASE_URL,
    CONF_EMAIL,
    CONF_ENABLE_BOOKABALL,
    CONF_ENABLE_PLAYTOMIC_BRIDGE,
    CONF_PASSWORD,
    CONF_PLAYTOMIC_SENSORS,
    DEFAULT_BASE_URL,
    PLATFORMS,
)
from .coordinator import PadelRadarCoordinator, merged_entry_settings
from .playtomic_bridge import PlaytomicBridge


@dataclass
class PadelRadarRuntimeData:
    """Runtime data attached to each PadelRadar config entry."""

    coordinator: PadelRadarCoordinator
    playtomic_bridge: PlaytomicBridge | None


type PadelRadarConfigEntry = ConfigEntry[PadelRadarRuntimeData]


async def async_setup_entry(
    hass: HomeAssistant, entry: PadelRadarConfigEntry
) -> bool:
    """Set up PadelRadar from a config entry."""
    settings = merged_entry_settings(entry)
    client: BookaballApiClient | None = None

    if settings.get(CONF_ENABLE_BOOKABALL, True):
        base_url = str(settings.get(CONF_BASE_URL, DEFAULT_BASE_URL))
        email = str(settings.get(CONF_EMAIL, ""))
        password = str(settings.get(CONF_PASSWORD, ""))
        client = BookaballApiClient(base_url=base_url, email=email, password=password)

    coordinator = PadelRadarCoordinator(hass=hass, entry=entry, client=client)

    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await coordinator.async_close()
        raise

    bridge: PlaytomicBridge | None = None
    if settings.get(CONF_ENABLE_PLAYTOMIC_BRIDGE, False):
        sensors = [str(s) for s in (settings.get(CONF_PLAYTOMIC_SENSORS) or [])]
        if sensors:
            bridge = PlaytomicBridge(coordinator=coordinator, sensor_entities=sensors)
            bridge.start()

    entry.runtime_data = PadelRadarRuntimeData(
        coordinator=coordinator,
        playtomic_bridge=bridge,
    )
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: PadelRadarConfigEntry
) -> bool:
    """Unload a config entry and close resources."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        if entry.runtime_data.playtomic_bridge is not None:
            entry.runtime_data.playtomic_bridge.stop()
        await entry.runtime_data.coordinator.async_close()
    return unload_ok


async def async_reload_entry(
    hass: HomeAssistant, entry: PadelRadarConfigEntry
) -> None:
    """Reload config entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)
