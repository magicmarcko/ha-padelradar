"""Geolocation, Haversine distance, OpenStreetMap Nominatim & OSRM driving-time resolver."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import math
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import aiohttp

try:
    import aiohttp as _aiohttp
except ImportError:  # pragma: no cover - stdlib-only test environment
    _aiohttp = None  # type: ignore[assignment]

from .catalog import lookup_known_club_coords

_LOGGER = logging.getLogger(__name__)

_EARTH_RADIUS_KM = 6371.0088
_NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
_OSRM_TABLE_URL = "https://router.project-osrm.org/table/v1/driving"
_USER_AGENT = "PadelRadar-HomeAssistant/1.0"


@dataclass(frozen=True, slots=True)
class ClubDistance:
    """Resolved coordinates, air distance, and car driving duration/distance."""

    lat: float
    lon: float
    air_km: float
    drive_minutes: float
    drive_road_km: float
    is_estimated: bool = False

    @property
    def summary_label_de(self) -> str:
        """Return German label like 'ca. 11 Min. (8,4 km)'."""
        road_str = f"{self.drive_road_km:.1f}".replace(".", ",")
        suffix = " (geschätzt)" if self.is_estimated else ""
        return f"ca. {round(self.drive_minutes)} Min. ({road_str} km){suffix}"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance between two WGS84 coordinates in km."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(d_lambda / 2.0) ** 2)
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return _EARTH_RADIUS_KM * c


def estimate_drive_fallback(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> ClubDistance:
    """Estimate road distance and driving minutes from air distance when OSRM is unavailable."""
    air = haversine_km(lat1, lon1, lat2, lon2)
    road_km = round(air * 1.32, 1)
    drive_min = round((road_km / 45.0) * 60.0, 1)
    min_bound = 2.0 if air > 0.3 else 0.5
    return ClubDistance(
        lat=lat2,
        lon=lon2,
        air_km=round(air, 1),
        drive_minutes=max(min_bound, drive_min),
        drive_road_km=road_km,
        is_estimated=True,
    )


def parse_osrm_table_response(
    payload: dict[str, Any],
    origin: tuple[float, float],
    coords: list[tuple[float, float]],
) -> list[ClubDistance]:
    """Parse OSRM /table/v1/driving response into ClubDistance items."""
    if payload.get("code") != "Ok":
        return [
            estimate_drive_fallback(origin[0], origin[1], lat, lon)
            for lat, lon in coords
        ]

    durations_matrix = payload.get("durations") or []
    distances_matrix = payload.get("distances") or []
    durations_row = durations_matrix[0] if durations_matrix else []
    distances_row = distances_matrix[0] if distances_matrix else []

    results: list[ClubDistance] = []
    for idx, (lat, lon) in enumerate(coords):
        dur_sec = durations_row[idx] if idx < len(durations_row) else None
        dist_m = distances_row[idx] if idx < len(distances_row) else None
        if dur_sec is None:
            results.append(estimate_drive_fallback(origin[0], origin[1], lat, lon))
            continue

        air = round(haversine_km(origin[0], origin[1], lat, lon), 1)
        drive_min = round(float(dur_sec) / 60.0, 1)
        road_km = (
            round(float(dist_m) / 1000.0, 1)
            if dist_m is not None
            else round(air * 1.32, 1)
        )
        results.append(
            ClubDistance(
                lat=lat,
                lon=lon,
                air_km=air,
                drive_minutes=drive_min,
                drive_road_km=road_km,
                is_estimated=False,
            )
        )
    return results


def passes_distance_filter(
    dist: ClubDistance | None,
    mode: str,
    max_drive_minutes: float,
    max_radius_km: float,
    allow_unknown: bool = True,
) -> bool:
    """Check whether a ClubDistance satisfies the selected distance filter mode."""
    if mode == "manual_only":
        return True
    if dist is None:
        return allow_unknown
    if mode == "drive_time":
        return dist.drive_minutes <= max_drive_minutes + 1e-6
    if mode == "radius_km":
        return dist.air_km <= max_radius_km + 1e-6
    if mode == "both":
        return (
            dist.drive_minutes <= max_drive_minutes + 1e-6
            and dist.air_km <= max_radius_km + 1e-6
        )
    return True


class GeoRoutingClient:
    """Geocodes clubs via catalog/Nominatim and resolves driving times via OSRM with caching."""

    def __init__(self, cache: dict[str, Any] | None = None) -> None:
        base = cache if isinstance(cache, dict) else {}
        self.cache: dict[str, Any] = {
            "coords": dict(base.get("coords") or {}),
            "routes": dict(base.get("routes") or {}),
        }
        self._negative_coords: set[str] = set()
        self.dirty = False

    def _coord_cache_key(
        self, club_name: str, street: str = "", postcode: str = "", city: str = ""
    ) -> str:
        return f"{club_name.strip().lower()}|{street.strip().lower()}|{postcode.strip().lower()}|{city.strip().lower()}"

    async def async_geocode_club(
        self,
        session: aiohttp.ClientSession,
        club_name: str,
        street: str = "",
        postcode: str = "",
        city: str = "",
    ) -> tuple[float, float] | None:
        """Resolve (lat, lon) via catalog, persistent cache, or OpenStreetMap Nominatim."""
        known = lookup_known_club_coords(club_name, city)
        if known is not None:
            return known

        key = self._coord_cache_key(club_name, street, postcode, city)
        cached = self.cache["coords"].get(key)
        if isinstance(cached, (list, tuple)) and len(cached) == 2:
            return (float(cached[0]), float(cached[1]))
        if key in self._negative_coords:
            return None

        queries: list[str] = []
        if street and (postcode or city):
            queries.append(f"{street}, {postcode} {city}, Deutschland".strip())
        if club_name and city:
            queries.append(f"{club_name}, {city}, Deutschland")
        if club_name:
            queries.append(f"{club_name} Padel Deutschland")
            queries.append(f"{club_name} Deutschland")

        for query in queries:
            try:
                async with session.get(
                    _NOMINATIM_URL,
                    params={
                        "q": query,
                        "format": "jsonv2",
                        "countrycodes": "de",
                        "limit": "1",
                    },
                    headers={"User-Agent": _USER_AGENT},
                    timeout=_aiohttp.ClientTimeout(total=10),
                ) as resp:
                    if resp.status == 200:
                        items = await resp.json()
                        if isinstance(items, list) and items:
                            lat = float(items[0]["lat"])
                            lon = float(items[0]["lon"])
                            self.cache["coords"][key] = [lat, lon]
                            self.dirty = True
                            return (lat, lon)
            except (asyncio.TimeoutError, KeyError, ValueError, Exception) as err:
                _LOGGER.debug("Nominatim lookup failed for %r: %s", query, err)

        self._negative_coords.add(key)
        return None

    async def async_resolve_distances(
        self,
        session: aiohttp.ClientSession,
        origin: tuple[float, float],
        clubs: dict[str, tuple[float, float]],
    ) -> dict[str, ClubDistance]:
        """Resolve driving time & road distance for {club_key: (lat, lon)} from origin."""
        results: dict[str, ClubDistance] = {}
        pending_keys: list[str] = []
        pending_coords: list[tuple[float, float]] = []

        for club_key, (lat, lon) in clubs.items():
            route_key = f"{origin[0]:.4f},{origin[1]:.4f}->{lat:.4f},{lon:.4f}"
            cached = self.cache["routes"].get(route_key)
            if isinstance(cached, dict) and not cached.get("is_estimated", False):
                results[club_key] = ClubDistance(
                    lat=lat,
                    lon=lon,
                    air_km=float(cached["air_km"]),
                    drive_minutes=float(cached["drive_minutes"]),
                    drive_road_km=float(cached["drive_road_km"]),
                    is_estimated=False,
                )
            else:
                pending_keys.append(club_key)
                pending_coords.append((lat, lon))

        if not pending_coords:
            return results

        # OSRM table API expects lon,lat pairs separated by ';'
        coord_parts = [f"{origin[1]:.6f},{origin[0]:.6f}"] + [
            f"{lon:.6f},{lat:.6f}" for lat, lon in pending_coords
        ]
        dest_indices = ";".join(str(i) for i in range(1, len(coord_parts)))
        url = f"{_OSRM_TABLE_URL}/{';'.join(coord_parts)}"

        resolved_list: list[ClubDistance] | None = None
        try:
            async with session.get(
                url,
                params={
                    "sources": "0",
                    "destinations": dest_indices,
                    "annotations": "duration,distance",
                },
                headers={"User-Agent": _USER_AGENT},
                timeout=_aiohttp.ClientTimeout(total=12),
            ) as resp:
                if resp.status == 200:
                    payload = await resp.json()
                    if isinstance(payload, dict):
                        resolved_list = parse_osrm_table_response(
                            payload, origin, pending_coords
                        )
        except (asyncio.TimeoutError, ValueError, Exception) as err:
            _LOGGER.debug("OSRM table lookup failed, using fallback estimate: %s", err)

        if resolved_list is None:
            resolved_list = [
                estimate_drive_fallback(origin[0], origin[1], lat, lon)
                for lat, lon in pending_coords
            ]

        for club_key, dist in zip(pending_keys, resolved_list, strict=True):
            results[club_key] = dist
            if not dist.is_estimated:
                route_key = (
                    f"{origin[0]:.4f},{origin[1]:.4f}->{dist.lat:.4f},{dist.lon:.4f}"
                )
                self.cache["routes"][route_key] = {
                    "air_km": dist.air_km,
                    "drive_minutes": dist.drive_minutes,
                    "drive_road_km": dist.drive_road_km,
                    "is_estimated": False,
                }
                self.dirty = True

        return results
