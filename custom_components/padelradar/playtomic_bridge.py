"""Playtomic Companion-App notification bridge for Home Assistant."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import Event, EventStateChangedData, callback
from homeassistant.helpers.event import async_track_state_change_event

if TYPE_CHECKING:
    from .coordinator import PadelRadarCoordinator

_LOGGER = logging.getLogger(__name__)


class PlaytomicBridge:
    """Listens to HA Android Companion App last_notification sensors for Playtomic matches."""

    def __init__(
        self,
        coordinator: PadelRadarCoordinator,
        sensor_entities: list[str],
    ) -> None:
        self._coordinator = coordinator
        self._sensor_entities = [s for s in sensor_entities if s]
        self._unsub: Any = None

    def start(self) -> None:
        """Subscribe to state change events on configured last_notification sensors."""
        if not self._sensor_entities:
            return
        self._unsub = async_track_state_change_event(
            self._coordinator.hass,
            self._sensor_entities,
            self._handle_sensor_event,
        )
        _LOGGER.debug(
            "PadelRadar Playtomic Bridge aktiv für: %s",
            ", ".join(self._sensor_entities),
        )

    def stop(self) -> None:
        """Unsubscribe from state change events."""
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    @callback
    def _handle_sensor_event(self, event: Event[EventStateChangedData]) -> None:
        new_state = event.data.get("new_state")
        if new_state is None or new_state.state in ("unknown", "unavailable", ""):
            return

        attrs = new_state.attributes or {}
        package = str(attrs.get("package") or "").lower()
        if "playtomic" not in package:
            return

        title = str(attrs.get("android.title") or attrs.get("title") or "").strip()
        body = str(
            attrs.get("android.bigText")
            or attrs.get("android.text")
            or new_state.state
            or ""
        ).strip()
        if not title and not body:
            return

        self._coordinator.hass.async_create_task(
            self._coordinator.async_process_playtomic_notification(title, body)
        )
