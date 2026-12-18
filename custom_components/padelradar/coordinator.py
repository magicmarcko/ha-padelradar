"""DataUpdateCoordinator, geo/OSRM resolution, and Playtomic bridge coordination for PadelRadar."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.ssl import get_default_context

from .api import BookaballApiClient, BookaballAuthError, BookaballConnectionError
from .const import (
    CONF_ACTIVE_DAYS,
    CONF_AUTO_SYNC_LEVEL,
    CONF_BASE_URL,
    CONF_DEFAULT_END_TIME,
    CONF_DEFAULT_START_TIME,
    CONF_DISTANCE_FILTER_MODE,
    CONF_ENABLE_BOOKABALL,
    CONF_LOCATION_IDS,
    CONF_LOCATION_NAMES,
    CONF_LOCATION_SELECTION_MODE,
    CONF_MATCH_TYPE,
    CONF_MAX_DAYS_AHEAD,
    CONF_MAX_DRIVE_MINUTES,
    CONF_MAX_RADIUS_KM,
    CONF_MIN_OPEN_SPOTS,
    CONF_NOTIFY_EXISTING_ON_STARTUP,
    CONF_ORIGIN_LAT,
    CONF_ORIGIN_LON,
    CONF_PER_DAY_SCHEDULE,
    CONF_PLAYER_LEVEL,
    CONF_SCAN_INTERVAL,
    CONF_USE_HA_HOME_LOCATION,
    CONF_USE_PER_DAY_TIMES,
    DEFAULT_BASE_URL,
    DEFAULT_END_TIME,
    DEFAULT_MAX_DAYS_AHEAD,
    DEFAULT_MAX_DRIVE_MINUTES,
    DEFAULT_MAX_RADIUS_KM,
    DEFAULT_MIN_OPEN_SPOTS,
    DEFAULT_PLAYER_LEVEL,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DEFAULT_START_TIME,
    DISTANCE_MODE_DRIVE_TIME,
    DOMAIN,
    LOCATION_MODE_AUTO_NEARBY,
    MATCH_TYPE_ALL,
    STORAGE_GEO_KEY,
    STORAGE_SEEN_PREFIX,
    STORAGE_VERSION,
    WEEKDAYS,
)
from .geo import ClubDistance, GeoRoutingClient, passes_distance_filter
from .matcher import (
    FilterConfig,
    ParsedMatch,
    format_distance_filter_summary,
    format_schedule_summary,
    matches_filter,
    parse_bookaball_match,
    parse_playtomic_notification,
    with_distance,
)
from .notifier import async_dispatch_notifications

_LOGGER = logging.getLogger(__name__)


@dataclass
class PadelRadarCoordinatorData:
    """Data exposed by PadelRadarCoordinator to entities."""

    matching_matches: list[ParsedMatch]
    total_open_matches: int
    nearby_clubs: list[dict[str, Any]]
    player_level: float
    distance_filter_summary: str
    schedule_summary: str
    last_checked: datetime


def merged_entry_settings(entry: ConfigEntry) -> dict[str, Any]:
    """Merge config entry data and options (options take precedence)."""
    return {**entry.data, **entry.options}


def resolve_origin(hass: HomeAssistant, settings: dict[str, Any]) -> tuple[float, float]:
    """Return origin (lat, lon) from HA home zone or custom coordinates."""
    if settings.get(CONF_USE_HA_HOME_LOCATION, True):
        return (float(hass.config.latitude), float(hass.config.longitude))
    lat = float(settings.get(CONF_ORIGIN_LAT, hass.config.latitude))
    lon = float(settings.get(CONF_ORIGIN_LON, hass.config.longitude))
    return (lat, lon)


def build_filter_config(
    settings: dict[str, Any], player_level_override: float | None = None
) -> FilterConfig:
    """Build a FilterConfig from merged config entry settings."""
    location_ids = tuple(str(x) for x in (settings.get(CONF_LOCATION_IDS) or []))
    active_days = tuple(
        str(x) for x in (settings.get(CONF_ACTIVE_DAYS) or list(WEEKDAYS))
    )
    use_per_day = bool(settings.get(CONF_USE_PER_DAY_TIMES, False))
    default_start = str(settings.get(CONF_DEFAULT_START_TIME, DEFAULT_START_TIME))
    default_end = str(settings.get(CONF_DEFAULT_END_TIME, DEFAULT_END_TIME))

    raw_per_day = settings.get(CONF_PER_DAY_SCHEDULE) or {}
    per_day_times: dict[str, tuple[str, str]] = {}
    for day_key in WEEKDAYS:
        start_val = raw_per_day.get(f"{day_key}_start") or default_start
        end_val = raw_per_day.get(f"{day_key}_end") or default_end
        per_day_times[day_key] = (str(start_val), str(end_val))

    player_level = (
        player_level_override
        if player_level_override is not None
        else float(settings.get(CONF_PLAYER_LEVEL, DEFAULT_PLAYER_LEVEL))
    )

    return FilterConfig(
        location_selection_mode=str(
            settings.get(CONF_LOCATION_SELECTION_MODE, LOCATION_MODE_AUTO_NEARBY)
        ),
        location_ids=location_ids,
        distance_filter_mode=str(
            settings.get(CONF_DISTANCE_FILTER_MODE, DISTANCE_MODE_DRIVE_TIME)
        ),
        max_drive_minutes=float(
            settings.get(CONF_MAX_DRIVE_MINUTES, DEFAULT_MAX_DRIVE_MINUTES)
        ),
        max_radius_km=float(settings.get(CONF_MAX_RADIUS_KM, DEFAULT_MAX_RADIUS_KM)),
        allow_unknown_distance=True,
        player_level=player_level,
        match_type=str(settings.get(CONF_MATCH_TYPE, MATCH_TYPE_ALL)),
        min_open_spots=int(settings.get(CONF_MIN_OPEN_SPOTS, DEFAULT_MIN_OPEN_SPOTS)),
        max_days_ahead=int(settings.get(CONF_MAX_DAYS_AHEAD, DEFAULT_MAX_DAYS_AHEAD)),
        active_days=active_days,
        default_start_time=default_start,
        default_end_time=default_end,
        use_per_day_times=use_per_day,
        per_day_times=per_day_times,
    )


class PadelRadarCoordinator(DataUpdateCoordinator[PadelRadarCoordinatorData]):
    """Coordinator polling Bookaball, resolving OSRM routes, and integrating Playtomic alerts."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: BookaballApiClient | None,
    ) -> None:
        self.entry = entry
        self.client = client
        self._own_session: aiohttp.ClientSession | None = None
        self.notifications_enabled = True

        self._seen_store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{STORAGE_SEEN_PREFIX}_{entry.entry_id}"
        )
        self._geo_store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, STORAGE_GEO_KEY
        )
        self._seen_matches: dict[str, str] | None = None
        self._geo_client: GeoRoutingClient | None = None
        self._playtomic_matches: dict[str, ParsedMatch] = {}
        self._initial_poll_done = False

        settings = merged_entry_settings(entry)
        scan_minutes = max(
            1, int(settings.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES))
        )

        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(minutes=scan_minutes),
        )

    def _get_http_session(self) -> aiohttp.ClientSession:
        if self.client is not None:
            return self.client.session
        if self._own_session is None or self._own_session.closed:
            connector = aiohttp.TCPConnector(ssl=get_default_context())
            self._own_session = aiohttp.ClientSession(connector=connector)
        return self._own_session

    async def async_close(self) -> None:
        """Close Bookaball client and/or standalone HTTP session."""
        if self.client is not None:
            await self.client.async_close()
        if self._own_session is not None and not self._own_session.closed:
            await self._own_session.close()
        self._own_session = None

    async def _async_load_seen(self) -> dict[str, str]:
        if self._seen_matches is None:
            stored = await self._seen_store.async_load()
            if isinstance(stored, dict) and isinstance(stored.get("seen"), dict):
                self._seen_matches = {
                    str(k): str(v) for k, v in stored["seen"].items()
                }
            else:
                self._seen_matches = {}
        return self._seen_matches

    async def _async_save_seen(self, seen: dict[str, str]) -> None:
        self._seen_matches = seen
        await self._seen_store.async_save({"seen": seen})

    async def _async_get_geo_client(self) -> GeoRoutingClient:
        if self._geo_client is None:
            stored = await self._geo_store.async_load()
            self._geo_client = GeoRoutingClient(
                stored if isinstance(stored, dict) else None
            )
        return self._geo_client

    async def _async_save_geo_cache_if_dirty(self) -> None:
        if self._geo_client is not None and self._geo_client.dirty:
            await self._geo_store.async_save(self._geo_client.cache)
            self._geo_client.dirty = False

    async def async_reset_seen(self) -> None:
        """Clear remembered seen matches and refresh."""
        await self._async_save_seen({})
        self._playtomic_matches.clear()
        await self.async_request_refresh()

    async def async_send_test_notification(self) -> None:
        """Send a test notification using current Push/Email settings."""
        settings = merged_entry_settings(self.entry)
        tz_name = str(self.hass.config.time_zone or "Europe/Berlin")
        base_url = str(settings.get(CONF_BASE_URL, DEFAULT_BASE_URL))
        loc_ids = [str(x) for x in (settings.get(CONF_LOCATION_IDS) or ["131"])]
        loc_names_map: dict[str, str] = settings.get(CONF_LOCATION_NAMES) or {}
        first_loc_id = loc_ids[0] if loc_ids else "131"
        first_loc_name = loc_names_map.get(first_loc_id, "The Padellers Troisdorf")

        sample_raw = {
            "id": 9999999,
            "startDateTime": (
                dt_util.utcnow() + timedelta(days=1, hours=3)
            ).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "duration": 90,
            "court": "Court 2",
            "courtType": "Indoor",
            "orderTotal": "€ 14,-",
            "status": "partially_completed",
            "inPast": False,
            "isCancelled": False,
            "isDisabled": False,
            "location": {
                "name": first_loc_name,
                "address": "Mendener Str. 4",
                "postcode": "53840",
                "city": "Troisdorf",
            },
            "courts": [
                {
                    "location_id": int(first_loc_id)
                    if first_loc_id.isdigit()
                    else first_loc_id
                }
            ],
            "sharedPayment": {
                "isOpenMatch": True,
                "splitBy": 4,
                "payments": [
                    {
                        "userId": 1,
                        "name": "Max Mustermann",
                        "paid": 1,
                        "userRating": {"bb": {"rating": 1.0, "verified": False}},
                    },
                    {
                        "userId": 2,
                        "name": "Anna Beispiel",
                        "paid": 1,
                        "userRating": {"bb": {"rating": 1.5, "verified": False}},
                    },
                ],
            },
            "ratingRestriction": {
                "matchType": "competitive",
                "minRating": 0.5,
                "maxRating": 2.0,
            },
        }
        sample_match = parse_bookaball_match(
            sample_raw,
            base_url=base_url,
            tz_name=tz_name,
            fallback_location_id=first_loc_id,
        )
        if sample_match is not None:
            sample_match = with_distance(
                sample_match,
                ClubDistance(
                    lat=50.8105,
                    lon=7.1363,
                    air_km=8.4,
                    drive_minutes=11.0,
                    drive_road_km=9.2,
                    is_estimated=False,
                ),
            )
            await async_dispatch_notifications(
                self.hass, settings, [sample_match], is_test=True
            )

    async def async_process_playtomic_notification(
        self, title: str, body: str
    ) -> None:
        """Process an incoming Playtomic Android notification from the Companion App."""
        settings = merged_entry_settings(self.entry)
        tz_name = str(self.hass.config.time_zone or "Europe/Berlin")
        now_utc = dt_util.utcnow()

        parsed = parse_playtomic_notification(
            title=title,
            body=body,
            now_utc=now_utc,
            tz_name=tz_name,
        )
        if parsed is None:
            return

        geo_client = await self._async_get_geo_client()
        http_session = self._get_http_session()
        origin = resolve_origin(self.hass, settings)

        coords = await geo_client.async_geocode_club(
            http_session, parsed.location_name
        )
        if coords is not None:
            dist_map = await geo_client.async_resolve_distances(
                http_session, origin, {parsed.location_id: coords}
            )
            parsed = with_distance(parsed, dist_map.get(parsed.location_id))
            await self._async_save_geo_cache_if_dirty()

        filter_cfg = build_filter_config(settings)
        if not matches_filter(parsed, filter_cfg, now_utc):
            _LOGGER.debug(
                "Playtomic-Match '%s' (%s) passt nicht zu den Filtern.",
                parsed.location_name,
                parsed.local_time_range_label,
            )
            return

        seen = await self._async_load_seen()
        if parsed.match_id in seen:
            return

        self._playtomic_matches[parsed.match_id] = parsed
        seen[parsed.match_id] = parsed.start_utc.isoformat()
        await self._async_save_seen(seen)

        if self.notifications_enabled:
            await async_dispatch_notifications(self.hass, settings, [parsed])

        # Refresh coordinator state immediately so dashboard sensors show the new match
        if self.data is not None:
            combined = self._merge_with_playtomic(
                [m for m in self.data.matching_matches if m.provider != "playtomic"],
                filter_cfg,
                now_utc,
            )
            self.async_set_updated_data(
                PadelRadarCoordinatorData(
                    matching_matches=combined,
                    total_open_matches=self.data.total_open_matches
                    + len(self._playtomic_matches),
                    nearby_clubs=self.data.nearby_clubs,
                    player_level=self.data.player_level,
                    distance_filter_summary=self.data.distance_filter_summary,
                    schedule_summary=self.data.schedule_summary,
                    last_checked=now_utc,
                )
            )

    def _merge_with_playtomic(
        self,
        bookaball_matches: list[ParsedMatch],
        filter_cfg: FilterConfig,
        now_utc: datetime,
    ) -> list[ParsedMatch]:
        # Prune expired Playtomic matches
        active_pt: dict[str, ParsedMatch] = {}
        for mid, pm in self._playtomic_matches.items():
            if pm.start_utc > now_utc and matches_filter(pm, filter_cfg, now_utc):
                active_pt[mid] = pm
        self._playtomic_matches = active_pt

        combined = list(bookaball_matches) + list(active_pt.values())
        combined.sort(key=lambda m: m.start_utc)
        return combined

    async def _async_update_data(self) -> PadelRadarCoordinatorData:
        settings = merged_entry_settings(self.entry)
        base_url = str(settings.get(CONF_BASE_URL, DEFAULT_BASE_URL))
        tz_name = str(self.hass.config.time_zone or "Europe/Berlin")
        now_utc = dt_util.utcnow()

        player_level = float(settings.get(CONF_PLAYER_LEVEL, DEFAULT_PLAYER_LEVEL))
        raw_matches: list[dict[str, Any]] = []
        loc_names_map: dict[str, str] = dict(settings.get(CONF_LOCATION_NAMES) or {})
        location_ids = [str(x) for x in (settings.get(CONF_LOCATION_IDS) or [])]
        selection_mode = str(
            settings.get(CONF_LOCATION_SELECTION_MODE, LOCATION_MODE_AUTO_NEARBY)
        )

        geo_client = await self._async_get_geo_client()
        http_session = self._get_http_session()
        origin = resolve_origin(self.hass, settings)

        bookaball_enabled = self.client is not None and settings.get(
            CONF_ENABLE_BOOKABALL, True
        )
        if bookaball_enabled:
            assert self.client is not None
            try:
                if settings.get(CONF_AUTO_SYNC_LEVEL, False):
                    remote_rating = await self.client.async_get_user_rating()
                    if remote_rating is not None:
                        player_level = remote_rating
                if not loc_names_map:
                    loc_names_map = await self.client.async_get_locations()
            except BookaballAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except BookaballConnectionError as err:
                raise UpdateFailed(str(err)) from err

        filter_cfg = build_filter_config(settings, player_level_override=player_level)

        # Geocode & resolve OSRM distances for all known configured locations first
        club_meta: dict[str, tuple[str, str, str, str]] = {
            lid: (lname, "", "", "") for lid, lname in loc_names_map.items()
        }
        club_coords: dict[str, tuple[float, float]] = {}
        for club_key, (cname, street, postcode, city) in club_meta.items():
            coords = await geo_client.async_geocode_club(
                http_session, cname, street=street, postcode=postcode, city=city
            )
            if coords is not None:
                club_coords[club_key] = coords

        dist_map = await geo_client.async_resolve_distances(
            http_session, origin, club_coords
        )

        if bookaball_enabled:
            assert self.client is not None
            if selection_mode == "selected_only" and location_ids:
                query_locs = location_ids
            elif loc_names_map:
                query_locs = [
                    lid
                    for lid in loc_names_map
                    if passes_distance_filter(
                        dist_map.get(lid),
                        mode=filter_cfg.distance_filter_mode,
                        max_drive_minutes=filter_cfg.max_drive_minutes,
                        max_radius_km=filter_cfg.max_radius_km,
                        allow_unknown=True,
                    )
                ]
            else:
                query_locs = []

            if loc_names_map and not query_locs:
                raw_matches = []
            else:
                try:
                    raw_matches = await self.client.async_get_open_matches(query_locs)
                except BookaballAuthError as err:
                    raise ConfigEntryAuthFailed(str(err)) from err
                except BookaballConnectionError as err:
                    raise UpdateFailed(str(err)) from err

        # Parse Bookaball matches & resolve any clubs not yet in dist_map
        parsed_bb: list[ParsedMatch] = []
        extra_coords: dict[str, tuple[float, float]] = {}
        fallback_loc = location_ids[0] if len(location_ids) == 1 else None

        for raw in raw_matches:
            parsed = parse_bookaball_match(
                raw,
                base_url=base_url,
                tz_name=tz_name,
                fallback_location_id=fallback_loc,
            )
            if parsed is None:
                continue
            parsed_bb.append(parsed)
            club_key = parsed.location_id or parsed.location_name
            if club_key not in club_meta:
                club_meta[club_key] = (
                    parsed.location_name,
                    parsed.street,
                    parsed.postcode,
                    parsed.city,
                )
            if club_key not in dist_map and club_key not in extra_coords:
                coords = await geo_client.async_geocode_club(
                    http_session,
                    parsed.location_name,
                    street=parsed.street,
                    postcode=parsed.postcode,
                    city=parsed.city,
                )
                if coords is not None:
                    extra_coords[club_key] = coords

        if extra_coords:
            dist_map.update(
                await geo_client.async_resolve_distances(
                    http_session, origin, extra_coords
                )
            )
        await self._async_save_geo_cache_if_dirty()

        enriched_bb: list[ParsedMatch] = []
        for m in parsed_bb:
            club_key = m.location_id or m.location_name
            enriched_bb.append(with_distance(m, dist_map.get(club_key)))

        total_open = sum(
            1
            for m in enriched_bb
            if not m.is_cancelled
            and not m.is_disabled
            and not m.in_past
            and m.start_utc > now_utc
            and m.is_open_match
            and m.open_spots > 0
        )

        matching_bb = [m for m in enriched_bb if matches_filter(m, filter_cfg, now_utc)]
        combined_matching = self._merge_with_playtomic(
            matching_bb, filter_cfg, now_utc
        )

        # Build nearby_clubs summary
        nearby_clubs: list[dict[str, Any]] = []
        for club_key, dist in dist_map.items():
            if passes_distance_filter(
                dist,
                mode=filter_cfg.distance_filter_mode,
                max_drive_minutes=filter_cfg.max_drive_minutes,
                max_radius_km=filter_cfg.max_radius_km,
                allow_unknown=True,
            ):
                cname = club_meta.get(club_key, (club_key, "", "", ""))[0]
                nearby_clubs.append(
                    {
                        "id": club_key,
                        "name": cname,
                        "air_km": dist.air_km,
                        "drive_minutes": dist.drive_minutes,
                        "drive_road_km": dist.drive_road_km,
                        "is_estimated": dist.is_estimated,
                    }
                )
        nearby_clubs.sort(key=lambda c: c["drive_minutes"])

        seen = await self._async_load_seen()
        pruned_seen: dict[str, str] = {}
        for mid, iso_str in seen.items():
            try:
                dt_val = datetime.fromisoformat(iso_str)
                if dt_val.tzinfo is None:
                    dt_val = dt_val.replace(tzinfo=timezone.utc)
                if dt_val > now_utc - timedelta(hours=2):
                    pruned_seen[mid] = iso_str
            except ValueError:
                continue

        new_matches = [m for m in combined_matching if m.match_id not in pruned_seen]

        should_notify = self.notifications_enabled and (
            self._initial_poll_done
            or bool(settings.get(CONF_NOTIFY_EXISTING_ON_STARTUP, True))
        )
        if new_matches and should_notify:
            await async_dispatch_notifications(self.hass, settings, new_matches)

        for m in combined_matching:
            pruned_seen[m.match_id] = m.start_utc.isoformat()

        if pruned_seen != seen:
            await self._async_save_seen(pruned_seen)

        self._initial_poll_done = True

        return PadelRadarCoordinatorData(
            matching_matches=combined_matching,
            total_open_matches=total_open + len(self._playtomic_matches),
            nearby_clubs=nearby_clubs,
            player_level=player_level,
            distance_filter_summary=format_distance_filter_summary(filter_cfg),
            schedule_summary=format_schedule_summary(filter_cfg),
            last_checked=now_utc,
        )
