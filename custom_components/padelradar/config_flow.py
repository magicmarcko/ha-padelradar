"""Config flow and options flow for PadelRadar."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult, section
from homeassistant.helpers import selector
from homeassistant.util.ssl import get_default_context

from .api import BookaballApiClient, BookaballAuthError, BookaballConnectionError
from .catalog import BOOKABALL_PROVIDERS
from .const import (
    CONF_ACTIVE_DAYS,
    CONF_AUTO_SYNC_LEVEL,
    CONF_BASE_URL,
    CONF_BOOKABALL_PROVIDER,
    CONF_CUSTOM_BASE_URL,
    CONF_DEFAULT_END_TIME,
    CONF_DEFAULT_START_TIME,
    CONF_DISTANCE_FILTER_MODE,
    CONF_EMAIL,
    CONF_EMAIL_DELIVERY_METHOD,
    CONF_EMAIL_RECIPIENTS,
    CONF_EMAIL_SETTINGS,
    CONF_ENABLE_BOOKABALL,
    CONF_ENABLE_PLAYTOMIC_BRIDGE,
    CONF_HA_EMAIL_SERVICE,
    CONF_LOCATION_IDS,
    CONF_LOCATION_NAMES,
    CONF_LOCATION_SELECTION_MODE,
    CONF_MATCH_TYPE,
    CONF_MAX_DAYS_AHEAD,
    CONF_MAX_DRIVE_MINUTES,
    CONF_MAX_RADIUS_KM,
    CONF_MIN_OPEN_SPOTS,
    CONF_NOTIFICATION_MODE,
    CONF_NOTIFY_EXISTING_ON_STARTUP,
    CONF_ORIGIN_LAT,
    CONF_ORIGIN_LON,
    CONF_PASSWORD,
    CONF_PER_DAY_SCHEDULE,
    CONF_PLAYER_LEVEL,
    CONF_PLAYTOMIC_SENSORS,
    CONF_PUSH_TARGETS,
    CONF_SCAN_INTERVAL,
    CONF_SMTP_HOST,
    CONF_SMTP_PASSWORD,
    CONF_SMTP_PORT,
    CONF_SMTP_SECURITY,
    CONF_SMTP_SENDER,
    CONF_SMTP_USERNAME,
    CONF_USE_HA_HOME_LOCATION,
    CONF_USE_PER_DAY_TIMES,
    DEFAULT_BASE_URL,
    DEFAULT_BOOKABALL_PROVIDER,
    DEFAULT_END_TIME,
    DEFAULT_MAX_DAYS_AHEAD,
    DEFAULT_MAX_DRIVE_MINUTES,
    DEFAULT_MAX_RADIUS_KM,
    DEFAULT_MIN_OPEN_SPOTS,
    DEFAULT_PLAYER_LEVEL,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DEFAULT_SMTP_PORT,
    DEFAULT_START_TIME,
    DEFAULT_TROISDORF_ID,
    DISTANCE_MODE_BOTH,
    DISTANCE_MODE_DRIVE_TIME,
    DISTANCE_MODE_MANUAL_ONLY,
    DISTANCE_MODE_RADIUS_KM,
    DOMAIN,
    EMAIL_METHOD_HA_SERVICE,
    EMAIL_METHOD_SMTP,
    LOCATION_MODE_AUTO_NEARBY,
    LOCATION_MODE_SELECTED_ONLY,
    MATCH_TYPE_ALL,
    MATCH_TYPE_COMPETITIVE,
    MATCH_TYPE_FRIENDLY,
    NOTIFICATION_MODE_BOTH,
    NOTIFICATION_MODE_EMAIL,
    NOTIFICATION_MODE_PUSH,
    SMTP_SECURITY_NONE,
    SMTP_SECURITY_SSL,
    SMTP_SECURITY_STARTTLS,
    WEEKDAY_LABELS_DE,
    WEEKDAYS,
)
from .geo import ClubDistance, GeoRoutingClient

_LOGGER = logging.getLogger(__name__)


def _discover_notify_services(hass: HomeAssistant) -> list[selector.SelectOptionDict]:
    notify_services = hass.services.async_services().get("notify", {})
    options: list[selector.SelectOptionDict] = []
    for svc in sorted(notify_services):
        if svc in ("send_message", "notify"):
            continue
        full_id = f"notify.{svc}"
        label = svc.replace("mobile_app_", "App: ").replace("_", " ").title()
        options.append({"value": full_id, "label": f"{label} ({full_id})"})
    return options


def _discover_notification_sensors(hass: HomeAssistant) -> list[str]:
    return [
        state.entity_id
        for state in hass.states.async_all("sensor")
        if state.entity_id.endswith("_last_notification")
    ]


async def _async_preview_location_distances(
    hass: HomeAssistant,
    locations: dict[str, str],
) -> dict[str, ClubDistance]:
    if not locations:
        return {}
    geo = GeoRoutingClient()
    connector = aiohttp.TCPConnector(ssl=get_default_context())
    origin = (float(hass.config.latitude), float(hass.config.longitude))
    async with aiohttp.ClientSession(connector=connector) as session:
        coords: dict[str, tuple[float, float]] = {}
        for lid, lname in locations.items():
            c = await geo.async_geocode_club(session, lname)
            if c is not None:
                coords[lid] = c
        return await geo.async_resolve_distances(session, origin, coords)


def _build_geo_schema(
    hass: HomeAssistant,
    locations: dict[str, str],
    distances: dict[str, ClubDistance],
    defaults: Mapping[str, Any],
) -> vol.Schema:
    loc_options: list[selector.SelectOptionDict] = []
    for lid, name in sorted(
        locations.items(),
        key=lambda item: (
            distances[item[0]].drive_minutes if item[0] in distances else 9999.0,
            item[1].lower(),
        ),
    ):
        dist = distances.get(lid)
        label = f"{name} ({dist.summary_label_de})" if dist else name
        loc_options.append({"value": lid, "label": label})

    if not loc_options:
        loc_options = [
            {"value": DEFAULT_TROISDORF_ID, "label": "The Padellers Troisdorf"}
        ]

    default_locs = list(defaults.get(CONF_LOCATION_IDS) or [])
    if not default_locs:
        max_min = float(defaults.get(CONF_MAX_DRIVE_MINUTES, DEFAULT_MAX_DRIVE_MINUTES))
        nearby = [
            lid for lid, d in distances.items() if d.drive_minutes <= max_min
        ]
        if nearby:
            default_locs = nearby
        elif DEFAULT_TROISDORF_ID in locations:
            default_locs = [DEFAULT_TROISDORF_ID]
        else:
            default_locs = [loc_options[0]["value"]]

    return vol.Schema(
        {
            vol.Required(
                CONF_USE_HA_HOME_LOCATION,
                default=bool(defaults.get(CONF_USE_HA_HOME_LOCATION, True)),
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_ORIGIN_LAT,
                default=float(defaults.get(CONF_ORIGIN_LAT, hass.config.latitude)),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=-90.0,
                    max=90.0,
                    step="any",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_ORIGIN_LON,
                default=float(defaults.get(CONF_ORIGIN_LON, hass.config.longitude)),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=-180.0,
                    max=180.0,
                    step="any",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_DISTANCE_FILTER_MODE,
                default=str(
                    defaults.get(CONF_DISTANCE_FILTER_MODE, DISTANCE_MODE_DRIVE_TIME)
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        DISTANCE_MODE_DRIVE_TIME,
                        DISTANCE_MODE_RADIUS_KM,
                        DISTANCE_MODE_BOTH,
                        DISTANCE_MODE_MANUAL_ONLY,
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="distance_filter_mode",
                )
            ),
            vol.Required(
                CONF_MAX_DRIVE_MINUTES,
                default=int(
                    defaults.get(CONF_MAX_DRIVE_MINUTES, DEFAULT_MAX_DRIVE_MINUTES)
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1,
                    max=180,
                    step=1,
                    unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_MAX_RADIUS_KM,
                default=int(defaults.get(CONF_MAX_RADIUS_KM, DEFAULT_MAX_RADIUS_KM)),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1,
                    max=200,
                    step=1,
                    unit_of_measurement="km",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_LOCATION_SELECTION_MODE,
                default=str(
                    defaults.get(
                        CONF_LOCATION_SELECTION_MODE, LOCATION_MODE_AUTO_NEARBY
                    )
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[LOCATION_MODE_AUTO_NEARBY, LOCATION_MODE_SELECTED_ONLY],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="location_selection_mode",
                )
            ),
            vol.Optional(
                CONF_LOCATION_IDS, default=default_locs
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=loc_options,
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    custom_value=True,
                )
            ),
        }
    )


def _build_filters_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    day_options: list[selector.SelectOptionDict] = [
        {"value": day, "label": WEEKDAY_LABELS_DE[day]} for day in WEEKDAYS
    ]
    default_start = str(defaults.get(CONF_DEFAULT_START_TIME, DEFAULT_START_TIME))
    default_end = str(defaults.get(CONF_DEFAULT_END_TIME, DEFAULT_END_TIME))
    raw_per_day = defaults.get(CONF_PER_DAY_SCHEDULE) or {}

    per_day_fields: dict[vol.Marker, Any] = {}
    for day in WEEKDAYS:
        per_day_fields[
            vol.Optional(
                f"{day}_start",
                default=str(raw_per_day.get(f"{day}_start") or default_start),
            )
        ] = selector.TimeSelector()
        per_day_fields[
            vol.Optional(
                f"{day}_end",
                default=str(raw_per_day.get(f"{day}_end") or default_end),
            )
        ] = selector.TimeSelector()

    return vol.Schema(
        {
            vol.Required(
                CONF_PLAYER_LEVEL,
                default=float(defaults.get(CONF_PLAYER_LEVEL, DEFAULT_PLAYER_LEVEL)),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.0,
                    max=7.0,
                    step=0.5,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_AUTO_SYNC_LEVEL,
                default=bool(defaults.get(CONF_AUTO_SYNC_LEVEL, False)),
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_MATCH_TYPE,
                default=str(defaults.get(CONF_MATCH_TYPE, MATCH_TYPE_ALL)),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[MATCH_TYPE_ALL, MATCH_TYPE_COMPETITIVE, MATCH_TYPE_FRIENDLY],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="match_type",
                )
            ),
            vol.Required(
                CONF_MIN_OPEN_SPOTS,
                default=int(defaults.get(CONF_MIN_OPEN_SPOTS, DEFAULT_MIN_OPEN_SPOTS)),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=3, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_MAX_DAYS_AHEAD,
                default=int(defaults.get(CONF_MAX_DAYS_AHEAD, DEFAULT_MAX_DAYS_AHEAD)),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=60, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=int(
                    defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES)
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=60, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_ACTIVE_DAYS,
                default=list(defaults.get(CONF_ACTIVE_DAYS) or list(WEEKDAYS)),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=day_options,
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_DEFAULT_START_TIME, default=default_start
            ): selector.TimeSelector(),
            vol.Required(
                CONF_DEFAULT_END_TIME, default=default_end
            ): selector.TimeSelector(),
            vol.Required(
                CONF_USE_PER_DAY_TIMES,
                default=bool(defaults.get(CONF_USE_PER_DAY_TIMES, False)),
            ): selector.BooleanSelector(),
            vol.Required(CONF_PER_DAY_SCHEDULE): section(
                vol.Schema(per_day_fields), {"collapsed": True}
            ),
        }
    )


def _build_notifications_schema(
    hass: HomeAssistant,
    defaults: Mapping[str, Any],
) -> vol.Schema:
    notify_options = _discover_notify_services(hass)
    default_push = list(defaults.get(CONF_PUSH_TARGETS) or [])
    if not default_push and notify_options:
        mobile_defaults = [
            opt["value"]
            for opt in notify_options
            if opt["value"].startswith("notify.mobile_app_")
        ]
        if mobile_defaults:
            default_push = mobile_defaults

    default_mode = defaults.get(CONF_NOTIFICATION_MODE)
    if not default_mode:
        default_mode = (
            NOTIFICATION_MODE_PUSH if default_push else NOTIFICATION_MODE_EMAIL
        )

    email_defaults = defaults.get(CONF_EMAIL_SETTINGS) or {}
    default_email_method = str(
        email_defaults.get(CONF_EMAIL_DELIVERY_METHOD)
        or defaults.get(CONF_EMAIL_DELIVERY_METHOD)
        or EMAIL_METHOD_SMTP
    )
    default_recipients = str(
        email_defaults.get(CONF_EMAIL_RECIPIENTS)
        or defaults.get(CONF_EMAIL_RECIPIENTS)
        or defaults.get(CONF_EMAIL)
        or ""
    )
    default_smtp_host = str(
        email_defaults.get(CONF_SMTP_HOST) or defaults.get(CONF_SMTP_HOST) or ""
    )
    default_smtp_port = int(
        email_defaults.get(CONF_SMTP_PORT)
        or defaults.get(CONF_SMTP_PORT)
        or DEFAULT_SMTP_PORT
    )
    default_smtp_sec = str(
        email_defaults.get(CONF_SMTP_SECURITY)
        or defaults.get(CONF_SMTP_SECURITY)
        or SMTP_SECURITY_STARTTLS
    )
    default_smtp_user = str(
        email_defaults.get(CONF_SMTP_USERNAME) or defaults.get(CONF_SMTP_USERNAME) or ""
    )
    default_smtp_pass = str(
        email_defaults.get(CONF_SMTP_PASSWORD) or defaults.get(CONF_SMTP_PASSWORD) or ""
    )
    default_smtp_sender = str(
        email_defaults.get(CONF_SMTP_SENDER) or defaults.get(CONF_SMTP_SENDER) or ""
    )
    default_ha_email = str(
        email_defaults.get(CONF_HA_EMAIL_SERVICE)
        or defaults.get(CONF_HA_EMAIL_SERVICE)
        or ""
    )

    email_schema_dict: dict[vol.Marker, Any] = {
        vol.Required(
            CONF_EMAIL_DELIVERY_METHOD, default=default_email_method
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[EMAIL_METHOD_SMTP, EMAIL_METHOD_HA_SERVICE],
                mode=selector.SelectSelectorMode.DROPDOWN,
                translation_key="email_delivery_method",
            )
        ),
        vol.Optional(
            CONF_EMAIL_RECIPIENTS,
            description={"suggested_value": default_recipients},
        ): selector.TextSelector(),
        vol.Optional(
            CONF_SMTP_HOST,
            description={"suggested_value": default_smtp_host},
        ): selector.TextSelector(),
        vol.Optional(
            CONF_SMTP_PORT, default=default_smtp_port
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=1, max=65535, step=1, mode=selector.NumberSelectorMode.BOX
            )
        ),
        vol.Optional(
            CONF_SMTP_SECURITY, default=default_smtp_sec
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    SMTP_SECURITY_STARTTLS,
                    SMTP_SECURITY_SSL,
                    SMTP_SECURITY_NONE,
                ],
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Optional(
            CONF_SMTP_USERNAME,
            description={"suggested_value": default_smtp_user},
        ): selector.TextSelector(),
        vol.Optional(
            CONF_SMTP_PASSWORD,
            description={"suggested_value": default_smtp_pass},
        ): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
        vol.Optional(
            CONF_SMTP_SENDER,
            description={"suggested_value": default_smtp_sender},
        ): selector.TextSelector(),
        vol.Optional(
            CONF_HA_EMAIL_SERVICE,
            description={"suggested_value": default_ha_email} if default_ha_email else {},
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=notify_options,
                multiple=False,
                custom_value=True,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
    }

    return vol.Schema(
        {
            vol.Required(
                CONF_NOTIFICATION_MODE, default=default_mode
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        NOTIFICATION_MODE_PUSH,
                        NOTIFICATION_MODE_EMAIL,
                        NOTIFICATION_MODE_BOTH,
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="notification_mode",
                )
            ),
            vol.Optional(
                CONF_PUSH_TARGETS, default=default_push
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=notify_options,
                    multiple=True,
                    custom_value=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_NOTIFY_EXISTING_ON_STARTUP,
                default=bool(defaults.get(CONF_NOTIFY_EXISTING_ON_STARTUP, True)),
            ): selector.BooleanSelector(),
            vol.Required(CONF_EMAIL_SETTINGS): section(
                vol.Schema(email_schema_dict), {"collapsed": False}
            ),
        }
    )


def _validate_notifications_input(user_input: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    mode = user_input.get(CONF_NOTIFICATION_MODE, NOTIFICATION_MODE_PUSH)
    push_targets = user_input.get(CONF_PUSH_TARGETS) or []
    email_cfg = user_input.get(CONF_EMAIL_SETTINGS) or {}

    if mode in (NOTIFICATION_MODE_PUSH, NOTIFICATION_MODE_BOTH) and not push_targets:
        errors[CONF_PUSH_TARGETS] = "push_target_required"

    if mode in (NOTIFICATION_MODE_EMAIL, NOTIFICATION_MODE_BOTH):
        method = email_cfg.get(CONF_EMAIL_DELIVERY_METHOD, EMAIL_METHOD_SMTP)
        if method == EMAIL_METHOD_SMTP:
            host = str(email_cfg.get(CONF_SMTP_HOST) or "").strip()
            recipients = str(email_cfg.get(CONF_EMAIL_RECIPIENTS) or "").strip()
            if not host or not recipients:
                errors["base"] = "smtp_config_required"
        elif method == EMAIL_METHOD_HA_SERVICE:
            ha_svc = str(email_cfg.get(CONF_HA_EMAIL_SERVICE) or "").strip()
            if not ha_svc:
                errors["base"] = "ha_email_service_required"

    return errors


class PadelRadarConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the 4-step PadelRadar setup flow."""

    VERSION = 1

    def __init__(self) -> None:
        self._account_data: dict[str, Any] = {}
        self._locations: dict[str, str] = {}
        self._location_distances: dict[str, ClubDistance] = {}
        self._user_rating: float = DEFAULT_PLAYER_LEVEL
        self._geo_data: dict[str, Any] = {}
        self._filter_data: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> PadelRadarOptionsFlow:
        """Return the options flow."""
        return PadelRadarOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 1: Bookaball account & Playtomic Companion-App bridge."""
        errors: dict[str, str] = {}
        detected_sensors = _discover_notification_sensors(self.hass)

        if user_input is not None:
            enable_bb = bool(user_input.get(CONF_ENABLE_BOOKABALL, True))
            enable_pt = bool(user_input.get(CONF_ENABLE_PLAYTOMIC_BRIDGE, False))
            pt_sensors = list(user_input.get(CONF_PLAYTOMIC_SENSORS) or [])

            if not enable_bb and not enable_pt:
                errors["base"] = "source_required"
            elif enable_pt and not pt_sensors:
                errors[CONF_PLAYTOMIC_SENSORS] = "playtomic_sensor_required"
            else:
                provider_key = str(
                    user_input.get(CONF_BOOKABALL_PROVIDER, DEFAULT_BOOKABALL_PROVIDER)
                )
                if provider_key == "custom":
                    base_url = str(user_input.get(CONF_CUSTOM_BASE_URL) or "").strip().rstrip("/")
                else:
                    base_url = BOOKABALL_PROVIDERS[provider_key]["base_url"]

                email = str(user_input.get(CONF_EMAIL) or "").strip()
                password = str(user_input.get(CONF_PASSWORD) or "")

                if enable_bb:
                    if not base_url:
                        errors[CONF_CUSTOM_BASE_URL] = "custom_url_required"
                    elif not email or not password:
                        errors["base"] = "credentials_required"
                    else:
                        unique_id = f"{base_url.lower()}::{email.lower()}"
                        await self.async_set_unique_id(unique_id)
                        self._abort_if_unique_id_configured()

                        client = BookaballApiClient(base_url, email, password)
                        try:
                            await client.async_login()
                            self._locations = await client.async_get_locations()
                            rating = await client.async_get_user_rating()
                            self._user_rating = (
                                rating if rating is not None else DEFAULT_PLAYER_LEVEL
                            )
                        except BookaballAuthError:
                            errors["base"] = "invalid_auth"
                        except BookaballConnectionError:
                            errors["base"] = "cannot_connect"
                        except Exception:  # noqa: BLE001
                            _LOGGER.exception("Unexpected error during Bookaball login")
                            errors["base"] = "unknown"
                        finally:
                            await client.async_close()
                else:
                    await self.async_set_unique_id("playtomic_bridge_only")
                    self._abort_if_unique_id_configured()

                if not errors:
                    self._account_data = {
                        CONF_ENABLE_BOOKABALL: enable_bb,
                        CONF_BOOKABALL_PROVIDER: provider_key,
                        CONF_BASE_URL: base_url or DEFAULT_BASE_URL,
                        CONF_EMAIL: email,
                        CONF_PASSWORD: password,
                        CONF_ENABLE_PLAYTOMIC_BRIDGE: enable_pt,
                        CONF_PLAYTOMIC_SENSORS: pt_sensors,
                    }
                    self._location_distances = await _async_preview_location_distances(
                        self.hass, self._locations
                    )
                    return await self.async_step_geo()

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ENABLE_BOOKABALL, default=True
                ): selector.BooleanSelector(),
                vol.Required(
                    CONF_BOOKABALL_PROVIDER, default=DEFAULT_BOOKABALL_PROVIDER
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=list(BOOKABALL_PROVIDERS.keys()),
                        mode=selector.SelectSelectorMode.DROPDOWN,
                        translation_key="bookaball_provider",
                    )
                ),
                vol.Optional(
                    CONF_CUSTOM_BASE_URL, description={"suggested_value": ""}
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.URL)
                ),
                vol.Optional(
                    CONF_EMAIL, description={"suggested_value": ""}
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.EMAIL)
                ),
                vol.Optional(
                    CONF_PASSWORD, description={"suggested_value": ""}
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
                vol.Required(
                    CONF_ENABLE_PLAYTOMIC_BRIDGE, default=bool(detected_sensors)
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_PLAYTOMIC_SENSORS, default=detected_sensors
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor", multiple=True)
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_geo(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 2: Origin, max driving time / radius, and locations."""
        errors: dict[str, str] = {}

        if user_input is not None:
            sel_mode = str(
                user_input.get(CONF_LOCATION_SELECTION_MODE, LOCATION_MODE_AUTO_NEARBY)
            )
            loc_ids = list(user_input.get(CONF_LOCATION_IDS) or [])
            if (
                self._account_data.get(CONF_ENABLE_BOOKABALL)
                and sel_mode == LOCATION_MODE_SELECTED_ONLY
                and not loc_ids
            ):
                errors[CONF_LOCATION_IDS] = "location_required"
            else:
                self._geo_data = dict(user_input)
                self._geo_data[CONF_LOCATION_NAMES] = self._locations
                return await self.async_step_filters()

        return self.async_show_form(
            step_id="geo",
            data_schema=_build_geo_schema(
                self.hass, self._locations, self._location_distances, {}
            ),
            errors=errors,
        )

    async def async_step_filters(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 3: Player level, active weekdays and start-time windows."""
        errors: dict[str, str] = {}

        if user_input is not None:
            if not user_input.get(CONF_ACTIVE_DAYS):
                errors[CONF_ACTIVE_DAYS] = "active_days_required"
            else:
                self._filter_data = dict(user_input)
                return await self.async_step_notifications()

        return self.async_show_form(
            step_id="filters",
            data_schema=_build_filters_schema({CONF_PLAYER_LEVEL: self._user_rating}),
            errors=errors,
        )

    async def async_step_notifications(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 4: Push and Email notification configuration."""
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = _validate_notifications_input(user_input)
            if not errors:
                full_data = {
                    **self._account_data,
                    **self._geo_data,
                    **self._filter_data,
                    **user_input,
                }
                provider_key = full_data.get(
                    CONF_BOOKABALL_PROVIDER, DEFAULT_BOOKABALL_PROVIDER
                )
                if full_data.get(CONF_ENABLE_BOOKABALL):
                    provider_name = BOOKABALL_PROVIDERS.get(provider_key, {}).get(
                        "name", "Bookaball"
                    )
                    title = f"PadelRadar ({provider_name})"
                else:
                    title = "PadelRadar (Playtomic)"
                return self.async_create_entry(title=title, data=full_data)

        defaults = {CONF_EMAIL: self._account_data.get(CONF_EMAIL, "")}
        return self.async_show_form(
            step_id="notifications",
            data_schema=_build_notifications_schema(self.hass, defaults),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> FlowResult:
        """Handle reauthentication when Bookaball credentials expire/change."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Confirm new Bookaball password on reauth."""
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()

        if user_input is not None:
            base_url = str(reauth_entry.data.get(CONF_BASE_URL, DEFAULT_BASE_URL))
            email = str(reauth_entry.data.get(CONF_EMAIL, ""))
            password = str(user_input.get(CONF_PASSWORD, ""))

            client = BookaballApiClient(base_url, email, password)
            try:
                await client.async_login()
            except BookaballAuthError:
                errors["base"] = "invalid_auth"
            except BookaballConnectionError:
                errors["base"] = "cannot_connect"
            finally:
                await client.async_close()

            if not errors:
                return self.async_update_reload_and_abort(
                    reauth_entry,
                    data_updates={CONF_PASSWORD: password},
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_PASSWORD): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "email": str(reauth_entry.data.get(CONF_EMAIL, ""))
            },
        )


class PadelRadarOptionsFlow(config_entries.OptionsFlow):
    """Options flow to freely reconfigure radius/drive time, days, times, Playtomic bridge, and alerts."""

    def __init__(self) -> None:
        self._locations: dict[str, str] | None = None
        self._distances: dict[str, ClubDistance] | None = None
        self._pending_geo: dict[str, Any] = {}
        self._pending_filters: dict[str, Any] = {}

    async def _async_ensure_locations(self) -> tuple[dict[str, str], dict[str, ClubDistance]]:
        if self._locations is not None and self._distances is not None:
            return self._locations, self._distances

        merged = {**self.config_entry.data, **self.config_entry.options}
        saved_locs = merged.get(CONF_LOCATION_NAMES) or {}
        if isinstance(saved_locs, dict) and saved_locs:
            self._locations = {str(k): str(v) for k, v in saved_locs.items()}
        else:
            self._locations = {DEFAULT_TROISDORF_ID: "The Padellers Troisdorf"}

        if merged.get(CONF_ENABLE_BOOKABALL, True):
            base_url = str(merged.get(CONF_BASE_URL, DEFAULT_BASE_URL))
            email = str(merged.get(CONF_EMAIL, ""))
            password = str(merged.get(CONF_PASSWORD, ""))
            if email and password:
                client = BookaballApiClient(base_url, email, password)
                try:
                    await client.async_login()
                    live_locs = await client.async_get_locations()
                    if live_locs:
                        self._locations = live_locs
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("Could not refresh Bookaball locations")
                finally:
                    await client.async_close()

        self._distances = await _async_preview_location_distances(
            self.hass, self._locations
        )
        return self._locations, self._distances

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Options Step 1: Geo, driving time / radius, locations & Playtomic bridge."""
        locations, distances = await self._async_ensure_locations()
        merged = {**self.config_entry.data, **self.config_entry.options}
        errors: dict[str, str] = {}

        if user_input is not None:
            sel_mode = str(
                user_input.get(CONF_LOCATION_SELECTION_MODE, LOCATION_MODE_AUTO_NEARBY)
            )
            loc_ids = list(user_input.get(CONF_LOCATION_IDS) or [])
            enable_pt = bool(user_input.get(CONF_ENABLE_PLAYTOMIC_BRIDGE, False))
            pt_sensors = list(user_input.get(CONF_PLAYTOMIC_SENSORS) or [])

            if (
                merged.get(CONF_ENABLE_BOOKABALL, True)
                and sel_mode == LOCATION_MODE_SELECTED_ONLY
                and not loc_ids
            ):
                errors[CONF_LOCATION_IDS] = "location_required"
            elif enable_pt and not pt_sensors:
                errors[CONF_PLAYTOMIC_SENSORS] = "playtomic_sensor_required"
            else:
                self._pending_geo = dict(user_input)
                self._pending_geo[CONF_LOCATION_NAMES] = locations
                return await self.async_step_filters()

        base_schema = _build_geo_schema(self.hass, locations, distances, merged)
        extended_schema = base_schema.extend(
            {
                vol.Required(
                    CONF_ENABLE_PLAYTOMIC_BRIDGE,
                    default=bool(merged.get(CONF_ENABLE_PLAYTOMIC_BRIDGE, False)),
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_PLAYTOMIC_SENSORS,
                    default=list(merged.get(CONF_PLAYTOMIC_SENSORS) or []),
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor", multiple=True)
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=extended_schema,
            errors=errors,
        )

    async def async_step_filters(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Options Step 2: Player level, active weekdays, and time windows."""
        merged = {**self.config_entry.data, **self.config_entry.options}
        errors: dict[str, str] = {}

        if user_input is not None:
            if not user_input.get(CONF_ACTIVE_DAYS):
                errors[CONF_ACTIVE_DAYS] = "active_days_required"
            else:
                self._pending_filters = dict(user_input)
                return await self.async_step_notifications()

        return self.async_show_form(
            step_id="filters",
            data_schema=_build_filters_schema(merged),
            errors=errors,
        )

    async def async_step_notifications(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Options Step 3: Push and Email settings."""
        merged = {**self.config_entry.data, **self.config_entry.options}
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = _validate_notifications_input(user_input)
            if not errors:
                new_options = {
                    **self.config_entry.options,
                    **self._pending_geo,
                    **self._pending_filters,
                    **user_input,
                }
                return self.async_create_entry(title="", data=new_options)

        return self.async_show_form(
            step_id="notifications",
            data_schema=_build_notifications_schema(self.hass, merged),
            errors=errors,
        )
