"""Constants for the PadelRadar Home Assistant integration."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "padelradar"

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.BUTTON,
]

DEFAULT_BASE_URL = "https://thepadellersdeutschland.bookaball.com"
DEFAULT_BOOKABALL_PROVIDER = "thepadellersdeutschland"
DEFAULT_TROISDORF_ID = "131"
DEFAULT_PLAYER_LEVEL = 1.0
DEFAULT_SCAN_INTERVAL_MINUTES = 5
DEFAULT_MIN_OPEN_SPOTS = 1
DEFAULT_MAX_DAYS_AHEAD = 0
DEFAULT_START_TIME = "19:30:00"
DEFAULT_END_TIME = "23:59:00"
DEFAULT_SMTP_PORT = 587
DEFAULT_MAX_DRIVE_MINUTES = 25
DEFAULT_MAX_RADIUS_KM = 25

EVENT_NEW_MATCH = f"{DOMAIN}_new_match"
STORAGE_SEEN_PREFIX = f"{DOMAIN}_seen"
STORAGE_GEO_KEY = f"{DOMAIN}_geo_cache"
STORAGE_VERSION = 1

# Step 1: Sources & Accounts
CONF_ENABLE_BOOKABALL = "enable_bookaball"
CONF_BOOKABALL_PROVIDER = "bookaball_provider"
CONF_CUSTOM_BASE_URL = "custom_base_url"
CONF_BASE_URL = "base_url"
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_ENABLE_PLAYTOMIC_BRIDGE = "enable_playtomic_bridge"
CONF_PLAYTOMIC_SENSORS = "playtomic_notification_sensors"

# Step 2: Geo / Radius / Driving Time
CONF_USE_HA_HOME_LOCATION = "use_ha_home_location"
CONF_ORIGIN_LAT = "origin_latitude"
CONF_ORIGIN_LON = "origin_longitude"
CONF_DISTANCE_FILTER_MODE = "distance_filter_mode"
CONF_MAX_DRIVE_MINUTES = "max_drive_minutes"
CONF_MAX_RADIUS_KM = "max_radius_km"
CONF_LOCATION_SELECTION_MODE = "location_selection_mode"
CONF_LOCATION_IDS = "location_ids"
CONF_LOCATION_NAMES = "location_names"

# Step 3: Filters & Schedule
CONF_PLAYER_LEVEL = "player_level"
CONF_AUTO_SYNC_LEVEL = "auto_sync_level"
CONF_MATCH_TYPE = "match_type"
CONF_MIN_OPEN_SPOTS = "min_open_spots"
CONF_MAX_DAYS_AHEAD = "max_days_ahead"
CONF_SCAN_INTERVAL = "scan_interval_minutes"

CONF_ACTIVE_DAYS = "active_days"
CONF_DEFAULT_START_TIME = "default_start_time"
CONF_DEFAULT_END_TIME = "default_end_time"
CONF_USE_PER_DAY_TIMES = "use_per_day_times"
CONF_PER_DAY_SCHEDULE = "per_day_schedule"

# Step 4: Notifications
CONF_NOTIFICATION_MODE = "notification_mode"
CONF_PUSH_TARGETS = "push_targets"
CONF_NOTIFY_EXISTING_ON_STARTUP = "notify_existing_on_startup"

CONF_EMAIL_SETTINGS = "email_settings"
CONF_EMAIL_DELIVERY_METHOD = "email_delivery_method"
CONF_EMAIL_RECIPIENTS = "email_recipients"
CONF_SMTP_HOST = "smtp_host"
CONF_SMTP_PORT = "smtp_port"
CONF_SMTP_SECURITY = "smtp_security"
CONF_SMTP_USERNAME = "smtp_username"
CONF_SMTP_PASSWORD = "smtp_password"
CONF_SMTP_SENDER = "smtp_sender"
CONF_HA_EMAIL_SERVICE = "ha_email_service"

DISTANCE_MODE_DRIVE_TIME = "drive_time"
DISTANCE_MODE_RADIUS_KM = "radius_km"
DISTANCE_MODE_BOTH = "both"
DISTANCE_MODE_MANUAL_ONLY = "manual_only"

LOCATION_MODE_AUTO_NEARBY = "auto_nearby"
LOCATION_MODE_SELECTED_ONLY = "selected_only"

NOTIFICATION_MODE_PUSH = "push"
NOTIFICATION_MODE_EMAIL = "email"
NOTIFICATION_MODE_BOTH = "both"

EMAIL_METHOD_SMTP = "smtp"
EMAIL_METHOD_HA_SERVICE = "ha_service"

SMTP_SECURITY_STARTTLS = "starttls"
SMTP_SECURITY_SSL = "ssl"
SMTP_SECURITY_NONE = "none"

MATCH_TYPE_ALL = "all"
MATCH_TYPE_COMPETITIVE = "competitive"
MATCH_TYPE_FRIENDLY = "friendly"

WEEKDAYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEKDAY_LABELS_DE: dict[str, str] = {
    "mon": "Montag",
    "tue": "Dienstag",
    "wed": "Mittwoch",
    "thu": "Donnerstag",
    "fri": "Freitag",
    "sat": "Samstag",
    "sun": "Sonntag",
}
