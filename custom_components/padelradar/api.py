"""Async API client for Bookaball (Laravel cookie + XSRF-TOKEN auth)."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any
from urllib.parse import unquote

import aiohttp
from yarl import URL

from homeassistant.util.ssl import get_default_context

_LOGGER = logging.getLogger(__name__)

_CSRF_META_RE = re.compile(
    r'<meta\s+name=["\']csrf-token["\']\s+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)


class BookaballError(Exception):
    """Base exception for Bookaball API errors."""


class BookaballAuthError(BookaballError):
    """Raised when login credentials or session fail."""


class BookaballConnectionError(BookaballError):
    """Raised on network, timeout, or unexpected server errors."""


class BookaballApiClient:
    """Async client for any Bookaball tenant in Germany."""

    def __init__(
        self,
        base_url: str,
        email: str,
        password: str,
        timeout_seconds: int = 20,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._email = email
        self._password = password
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        self._session: aiohttp.ClientSession | None = None
        self._meta_csrf_token: str | None = None
        self._logged_in = False
        self._cached_locations: dict[str, str] | None = None

    @property
    def base_url(self) -> str:
        """Return normalized tenant base URL."""
        return self._base_url

    @property
    def session(self) -> aiohttp.ClientSession:
        """Return active aiohttp session (useful for OSRM/Nominatim calls)."""
        return self._ensure_session()

    def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(ssl=get_default_context())
            self._session = aiohttp.ClientSession(
                connector=connector,
                cookie_jar=aiohttp.CookieJar(),
                timeout=self._timeout,
            )
        return self._session

    async def async_close(self) -> None:
        """Close the dedicated aiohttp session."""
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None
        self._logged_in = False

    def _reset_cookies(self) -> None:
        if self._session is not None and not self._session.closed:
            self._session.cookie_jar.clear()
        self._meta_csrf_token = None
        self._logged_in = False

    def _get_xsrf_token(self) -> str | None:
        session = self._ensure_session()
        cookies = session.cookie_jar.filter_cookies(URL(self._base_url))
        xsrf = cookies.get("XSRF-TOKEN")
        if xsrf and xsrf.value:
            return unquote(xsrf.value)
        return None

    def _build_api_headers(self, include_json_ct: bool = False) -> dict[str, str]:
        headers: dict[str, str] = {
            "Accept": "application/json, text/plain, */*",
            "X-Requested-With": "XMLHttpRequest",
            "Locale": "de",
            "User-Agent": "PadelRadar-HomeAssistant/1.0",
        }
        if include_json_ct:
            headers["Content-Type"] = "application/json"
        xsrf = self._get_xsrf_token()
        if xsrf:
            headers["X-XSRF-TOKEN"] = xsrf
        if self._meta_csrf_token:
            headers["X-CSRF-TOKEN"] = self._meta_csrf_token
        return headers

    async def async_login(self) -> dict[str, Any]:
        """Authenticate against Bookaball and return /api/me payload."""
        session = self._ensure_session()
        self._reset_cookies()

        login_page_url = f"{self._base_url}/de/login"
        try:
            async with session.get(
                login_page_url,
                headers={"User-Agent": "PadelRadar-HomeAssistant/1.0"},
                allow_redirects=True,
            ) as resp:
                if resp.status >= 500:
                    raise BookaballConnectionError(
                        f"Bookaball login page returned HTTP {resp.status}"
                    )
                html_text = await resp.text()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise BookaballConnectionError(
                f"Verbindung zu {login_page_url} fehlgeschlagen: {err}"
            ) from err

        match = _CSRF_META_RE.search(html_text)
        if match:
            self._meta_csrf_token = match.group(1)

        login_api_url = f"{self._base_url}/api/auth/login"
        payload = {
            "email": self._email,
            "password": self._password,
            "remember": True,
        }
        try:
            async with session.post(
                login_api_url,
                json=payload,
                headers=self._build_api_headers(include_json_ct=True),
            ) as resp:
                if resp.status in (401, 422):
                    raise BookaballAuthError("Ungültige Bookaball-Zugangsdaten.")
                if resp.status == 419:
                    raise BookaballConnectionError("CSRF-Token abgelehnt (HTTP 419).")
                if resp.status >= 400:
                    body = await resp.text()
                    raise BookaballConnectionError(
                        f"Login fehlgeschlagen (HTTP {resp.status}): {body[:200]}"
                    )
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise BookaballConnectionError(
                f"Login-Anfrage an Bookaball fehlgeschlagen: {err}"
            ) from err

        me_data = await self._async_get_json_raw("/api/me")
        self._logged_in = True
        return me_data

    async def _async_get_json_raw(
        self, path: str, params: dict[str, str] | None = None
    ) -> Any:
        session = self._ensure_session()
        url = f"{self._base_url}{path}"
        try:
            async with session.get(
                url,
                params=params,
                headers=self._build_api_headers(),
                allow_redirects=True,
            ) as resp:
                if resp.status in (401, 419):
                    raise BookaballAuthError(f"Nicht autorisiert ({resp.status}).")
                content_type = resp.headers.get("Content-Type", "").lower()
                if "json" not in content_type:
                    raise BookaballAuthError(
                        f"Unerwarteter Content-Type ({content_type}) statt JSON – Session abgelaufen."
                    )
                if resp.status >= 400:
                    body = await resp.text()
                    raise BookaballConnectionError(
                        f"API-Fehler {resp.status} für {path}: {body[:200]}"
                    )
                return await resp.json()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise BookaballConnectionError(
                f"API-Anfrage {path} fehlgeschlagen: {err}"
            ) from err

    async def _async_get_json(
        self, path: str, params: dict[str, str] | None = None
    ) -> Any:
        """Perform an authenticated GET request with automatic re-login once."""
        if not self._logged_in:
            await self.async_login()

        try:
            return await self._async_get_json_raw(path, params=params)
        except BookaballAuthError:
            _LOGGER.debug("Bookaball session expired, attempting re-login")
            await self.async_login()
            return await self._async_get_json_raw(path, params=params)

    async def async_get_locations(self) -> dict[str, str]:
        """Return mapping {location_id: location_name} from /api/locations."""
        raw = await self._async_get_json("/api/locations")
        items = raw.get("data", []) if isinstance(raw, dict) else raw
        locations: dict[str, str] = {}
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and item.get("id") is not None:
                    locations[str(item["id"])] = str(
                        item.get("name") or f"Standort {item['id']}"
                    )
        if locations:
            self._cached_locations = locations
        return locations

    async def async_get_user_rating(self) -> float | None:
        """Fetch current user's Bookaball rating from /api/user-rating."""
        raw = await self._async_get_json("/api/user-rating")
        data = raw.get("data") if isinstance(raw, dict) else None
        if isinstance(data, dict):
            bb = data.get("bb")
            if isinstance(bb, dict) and bb.get("rating") is not None:
                try:
                    return float(bb["rating"])
                except (TypeError, ValueError):
                    return None
        return None

    async def async_get_open_matches(
        self, location_ids: list[str]
    ) -> list[dict[str, Any]]:
        """Fetch open matches for the given location IDs (never omit filter[location_id])."""
        clean_ids = [str(x).strip() for x in location_ids if str(x).strip()]
        if not clean_ids:
            locs = self._cached_locations or await self.async_get_locations()
            clean_ids = list(locs.keys())
            if not clean_ids:
                return []

        all_items: list[dict[str, Any]] = []
        filter_loc = ",".join(clean_ids)

        for page in range(1, 11):
            params: dict[str, str] = {
                "sort": "start_time",
                "page": str(page),
                "per_page": "50",
                "filter[location_id]": filter_loc,
            }

            payload = await self._async_get_json("/api/open-matches", params=params)
            if not isinstance(payload, dict):
                break
            page_items = payload.get("data") or []
            if not isinstance(page_items, list) or not page_items:
                break
            all_items.extend(item for item in page_items if isinstance(item, dict))

            total = int(payload.get("total") or len(all_items))
            if len(all_items) >= total:
                break

        return all_items
