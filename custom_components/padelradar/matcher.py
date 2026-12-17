"""Pure-Python parsing, distance/schedule filtering, and notification formatting for PadelRadar."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone, tzinfo
import hashlib
import html
import re
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .geo import ClubDistance, passes_distance_filter

WEEKDAYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEKDAY_SHORT_DE: tuple[str, ...] = ("Mo.", "Di.", "Mi.", "Do.", "Fr.", "Sa.", "So.")
WEEKDAY_LONG_DE: tuple[str, ...] = (
    "Montag",
    "Dienstag",
    "Mittwoch",
    "Donnerstag",
    "Freitag",
    "Samstag",
    "Sonntag",
)

_WEEKDAY_WORD_MAP: dict[str, int] = {
    "montag": 0,
    "mo": 0,
    "monday": 0,
    "mon": 0,
    "dienstag": 1,
    "di": 1,
    "tuesday": 1,
    "tue": 1,
    "mittwoch": 2,
    "mi": 2,
    "wednesday": 2,
    "wed": 2,
    "donnerstag": 3,
    "do": 3,
    "thursday": 3,
    "thu": 3,
    "freitag": 4,
    "fr": 4,
    "friday": 4,
    "fri": 4,
    "samstag": 5,
    "sa": 5,
    "saturday": 5,
    "sat": 5,
    "sonntag": 6,
    "so": 6,
    "sunday": 6,
    "sun": 6,
}

_TIME_RANGE_RE = re.compile(
    r"\b([01]?\d|2[0-3]):([0-5]\d)(?:\s*[–\-]\s*([01]?\d|2[0-3]):([0-5]\d))?\b"
)
_DATE_DMY_RE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(?:(\d{2,4}))?\b")
_LEVEL_RANGE_RE = re.compile(
    r"(?:level|lvl|stufe)\s*[:.]?\s*(\d+(?:[.,]\d+)?)\s*(?:[-–/]|bis|to)\s*(\d+(?:[.,]\d+)?)",
    re.IGNORECASE,
)
_CLUB_IN_RE = re.compile(
    r"(?:offenes spiel|open match|neues spiel|match|spiel)\s+(?:bei|in|im|at|@)\s+([^\n•|–]+?)(?:\s+-\s+|\s*$|\n|•|\||–)",
    re.IGNORECASE,
)
_PT_IGNORE_KEYWORDS = (
    "chat",
    "nachricht von",
    "message from",
    "ergebnis eintragen",
    "enter result",
    "bewerte",
    "rate ",
    "zahlung",
    "payment",
    "rechnung",
    "invoice",
)
_PT_MATCH_KEYWORDS = (
    "offenes spiel",
    "open match",
    "spiel bei",
    "match at",
    "match in",
    "spieler gesucht",
    "platz frei",
    "level",
    "lvl",
)


@dataclass(frozen=True, slots=True)
class ParsedMatch:
    """Normalized representation of an open match from Bookaball or Playtomic."""

    match_id: str
    provider: str
    start_utc: datetime
    local_start: datetime
    local_end: datetime
    duration_minutes: int
    location_id: str
    location_name: str
    court: str
    court_type: str
    is_open_match: bool
    split_by: int
    joined_count: int
    open_spots: int
    players: list[str]
    match_type: str
    min_rating: float | None
    max_rating: float | None
    price: str
    status: str
    in_past: bool
    is_cancelled: bool
    is_disabled: bool
    join_url: str
    street: str = ""
    postcode: str = ""
    city: str = ""
    air_distance_km: float | None = None
    drive_minutes: float | None = None
    drive_road_km: float | None = None
    drive_is_estimated: bool = False

    @property
    def provider_label(self) -> str:
        """Return display name for the match provider."""
        return "Playtomic" if self.provider == "playtomic" else "Bookaball"

    @property
    def level_range_label(self) -> str:
        """Return a human-readable level range string."""
        if self.min_rating is not None and self.max_rating is not None:
            return f"{self.min_rating:g}–{self.max_rating:g}"
        if self.min_rating is not None:
            return f"ab {self.min_rating:g}"
        if self.max_rating is not None:
            return f"bis {self.max_rating:g}"
        return "Alle Level"

    @property
    def match_type_label_de(self) -> str:
        """Return German label for match type."""
        if self.match_type == "competitive":
            return "Competitive"
        if self.match_type == "friendly":
            return "Friendly"
        return "Offen"

    @property
    def local_date_label_de(self) -> str:
        """Return German date string like 'Mo. 21.12.2026'."""
        wd = WEEKDAY_SHORT_DE[self.local_start.weekday()]
        return f"{wd} {self.local_start.strftime('%d.%m.%Y')}"

    @property
    def local_time_range_label(self) -> str:
        """Return time range string like '19:30–21:00 Uhr'."""
        return (
            f"{self.local_start.strftime('%H:%M')}–"
            f"{self.local_end.strftime('%H:%M')} Uhr"
        )

    @property
    def distance_label_de(self) -> str:
        """Return German driving time & road distance label if resolved."""
        if self.drive_minutes is None or self.drive_road_km is None:
            return ""
        road_str = f"{self.drive_road_km:.1f}".replace(".", ",")
        suffix = " (geschätzt)" if self.drive_is_estimated else ""
        return f"ca. {round(self.drive_minutes)} Min. ({road_str} km){suffix}"

    def to_attribute_dict(self) -> dict[str, Any]:
        """Serialize match for Home Assistant entity attributes and bus events."""
        return {
            "id": self.match_id,
            "provider": self.provider,
            "provider_label": self.provider_label,
            "location_id": self.location_id,
            "location_name": self.location_name,
            "city": self.city,
            "court": self.court,
            "court_type": self.court_type,
            "date": self.local_date_label_de,
            "weekday": WEEKDAY_LONG_DE[self.local_start.weekday()],
            "start_time": self.local_start.strftime("%H:%M"),
            "end_time": self.local_end.strftime("%H:%M"),
            "start_iso": self.local_start.isoformat(),
            "duration_minutes": self.duration_minutes,
            "open_spots": self.open_spots,
            "max_spots": self.split_by,
            "joined_count": self.joined_count,
            "players": list(self.players),
            "match_type": self.match_type,
            "min_rating": self.min_rating,
            "max_rating": self.max_rating,
            "level_range": self.level_range_label,
            "price": self.price,
            "status": self.status,
            "air_distance_km": self.air_distance_km,
            "drive_minutes": self.drive_minutes,
            "drive_road_km": self.drive_road_km,
            "drive_is_estimated": self.drive_is_estimated,
            "distance_label": self.distance_label_de,
            "join_url": self.join_url,
        }


@dataclass(frozen=True, slots=True)
class FilterConfig:
    """User-configurable geo, level, and schedule rules."""

    location_selection_mode: str = "auto_nearby"
    location_ids: tuple[str, ...] = ()
    distance_filter_mode: str = "drive_time"
    max_drive_minutes: float = 25.0
    max_radius_km: float = 25.0
    allow_unknown_distance: bool = True
    player_level: float = 1.0
    match_type: str = "all"
    min_open_spots: int = 1
    max_days_ahead: int = 0
    active_days: tuple[str, ...] = WEEKDAYS
    default_start_time: str = "19:30:00"
    default_end_time: str = "23:59:00"
    use_per_day_times: bool = False
    per_day_times: dict[str, tuple[str, str]] = field(default_factory=dict)


def _resolve_timezone(tz_name: str | tzinfo) -> tzinfo:
    if isinstance(tz_name, tzinfo):
        return tz_name
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        if tz_name.upper() == "UTC":
            return timezone.utc
        return timezone(timedelta(hours=1), "CET")


def parse_hm_time(value: str | time) -> time:
    """Parse 'HH:MM' or 'HH:MM:SS' into a datetime.time(hour, minute)."""
    if isinstance(value, time):
        return time(value.hour, value.minute)
    raw = str(value).strip()
    parts = raw.split(":")
    if len(parts) < 2:
        raise ValueError(f"Invalid time string: {value!r}")
    return time(int(parts[0]), int(parts[1]))


def with_distance(match: ParsedMatch, dist: ClubDistance | None) -> ParsedMatch:
    """Return a copy of ParsedMatch enriched with resolved ClubDistance."""
    if dist is None:
        return match
    return replace(
        match,
        air_distance_km=dist.air_km,
        drive_minutes=dist.drive_minutes,
        drive_road_km=dist.drive_road_km,
        drive_is_estimated=dist.is_estimated,
    )


def _format_rating(val: Any) -> str | None:
    if val is None:
        return None
    try:
        return f"{float(val):g}"
    except (TypeError, ValueError):
        return None


def parse_bookaball_match(
    raw: dict[str, Any],
    base_url: str,
    tz_name: str | tzinfo = "Europe/Berlin",
    fallback_location_id: str | None = None,
) -> ParsedMatch | None:
    """Parse a raw Bookaball /api/open-matches item into a ParsedMatch."""
    raw_id = raw.get("id")
    start_dt_raw = raw.get("startDateTime")
    if raw_id is None or not start_dt_raw:
        return None

    try:
        start_utc = datetime.fromisoformat(str(start_dt_raw).replace("Z", "+00:00"))
        if start_utc.tzinfo is None:
            start_utc = start_utc.replace(tzinfo=timezone.utc)
        local_tz = _resolve_timezone(tz_name)
        local_start = start_utc.astimezone(local_tz)
    except (ValueError, KeyError):
        return None

    duration_minutes = int(raw.get("duration") or 90)
    local_end = local_start + timedelta(minutes=duration_minutes)

    courts = raw.get("courts") or []
    location_id = ""
    if isinstance(courts, list) and courts and isinstance(courts[0], dict):
        if courts[0].get("location_id") is not None:
            location_id = str(courts[0]["location_id"])
    if not location_id and raw.get("location_id") is not None:
        location_id = str(raw["location_id"])
    if not location_id and fallback_location_id:
        location_id = str(fallback_location_id)

    location_obj = raw.get("location") or {}
    location_name = str(location_obj.get("name") or "Unbekannter Standort")
    street = str(location_obj.get("address") or "")
    postcode = str(location_obj.get("postcode") or "")
    city = str(location_obj.get("city") or "")

    shared = raw.get("sharedPayment") or {}
    is_open_match = bool(shared.get("isOpenMatch", True))
    split_by = int(shared.get("splitBy") or 4)
    payments = shared.get("payments") or []
    paid_payments = [p for p in payments if isinstance(p, dict) and p.get("paid")]
    joined_count = len(paid_payments)
    open_spots = max(0, split_by - joined_count)

    players: list[str] = []
    for p in paid_payments:
        name = str(p.get("name") or "Spieler").strip()
        bb_rating = ((p.get("userRating") or {}).get("bb") or {}).get("rating")
        rating_str = _format_rating(bb_rating)
        players.append(f"{name} ({rating_str})" if rating_str else name)

    rr = raw.get("ratingRestriction") or {}
    match_type = str(rr.get("matchType") or "all").lower()
    min_rating = float(rr["minRating"]) if rr.get("minRating") is not None else None
    max_rating = float(rr["maxRating"]) if rr.get("maxRating") is not None else None

    match_id = f"bb_{raw_id}"
    clean_base = base_url.rstrip("/")
    if location_id:
        join_url = f"{clean_base}/de/dashboard?location={location_id}&booking={raw_id}"
    else:
        join_url = f"{clean_base}/de/dashboard?booking={raw_id}"

    return ParsedMatch(
        match_id=match_id,
        provider="bookaball",
        start_utc=start_utc,
        local_start=local_start,
        local_end=local_end,
        duration_minutes=duration_minutes,
        location_id=location_id,
        location_name=location_name,
        court=str(raw.get("court") or "Court"),
        court_type=str(raw.get("courtType") or ""),
        is_open_match=is_open_match,
        split_by=split_by,
        joined_count=joined_count,
        open_spots=open_spots,
        players=players,
        match_type=match_type,
        min_rating=min_rating,
        max_rating=max_rating,
        price=str(raw.get("orderTotal") or raw.get("total") or ""),
        status=str(raw.get("status") or ""),
        in_past=bool(raw.get("inPast", False)),
        is_cancelled=bool(raw.get("isCancelled", False)),
        is_disabled=bool(raw.get("isDisabled", False)),
        join_url=join_url,
        street=street,
        postcode=postcode,
        city=city,
    )


def parse_playtomic_notification(
    title: str,
    body: str,
    now_utc: datetime,
    tz_name: str | tzinfo = "Europe/Berlin",
    deep_link: str = "https://app.playtomic.io",
) -> ParsedMatch | None:
    """Parse an Android Playtomic notification into a ParsedMatch."""
    full_text = f"{title}\n{body}".strip()
    if not full_text:
        return None
    lower_text = full_text.lower()

    has_ignore = any(kw in lower_text for kw in _PT_IGNORE_KEYWORDS)
    has_match_kw = any(kw in lower_text for kw in _PT_MATCH_KEYWORDS)
    if has_ignore and not has_match_kw:
        return None

    time_match = _TIME_RANGE_RE.search(full_text)
    if not time_match:
        return None

    start_h, start_m = int(time_match.group(1)), int(time_match.group(2))
    start_t = time(start_h, start_m)

    duration_minutes = 90
    if time_match.group(3) and time_match.group(4):
        end_h, end_m = int(time_match.group(3)), int(time_match.group(4))
        delta_min = (end_h * 60 + end_m) - (start_h * 60 + start_m)
        if 30 <= delta_min <= 240:
            duration_minutes = delta_min

    local_tz = _resolve_timezone(tz_name)
    local_now = now_utc.astimezone(local_tz)
    match_date: date | None = None

    if "heute" in lower_text or "today" in lower_text:
        match_date = local_now.date()
    elif "morgen" in lower_text or "tomorrow" in lower_text:
        match_date = local_now.date() + timedelta(days=1)
    else:
        dmy = _DATE_DMY_RE.search(full_text)
        if dmy:
            day_i, month_i = int(dmy.group(1)), int(dmy.group(2))
            year_raw = dmy.group(3)
            year_i = (
                int(year_raw) + 2000
                if year_raw and len(year_raw) == 2
                else int(year_raw)
                if year_raw
                else local_now.year
            )
            try:
                candidate = date(year_i, month_i, day_i)
                if not year_raw and candidate < local_now.date() - timedelta(days=1):
                    candidate = date(year_i + 1, month_i, day_i)
                match_date = candidate
            except ValueError:
                match_date = None

        if match_date is None:
            for word in re.findall(r"[a-zäöüß]+", lower_text):
                if word in _WEEKDAY_WORD_MAP:
                    target_wd = _WEEKDAY_WORD_MAP[word]
                    days_ahead = (target_wd - local_now.weekday()) % 7
                    if days_ahead == 0 and start_t <= local_now.time():
                        days_ahead = 7
                    match_date = local_now.date() + timedelta(days=days_ahead)
                    break

    if match_date is None:
        match_date = (
            local_now.date()
            if start_t > local_now.time()
            else local_now.date() + timedelta(days=1)
        )

    local_start = datetime(
        match_date.year,
        match_date.month,
        match_date.day,
        start_t.hour,
        start_t.minute,
        tzinfo=local_tz,
    )
    local_end = local_start + timedelta(minutes=duration_minutes)
    start_utc = local_start.astimezone(timezone.utc)

    # Extract club name
    club_name = ""
    club_match = _CLUB_IN_RE.search(full_text)
    if club_match:
        club_name = club_match.group(1).strip(" .,:;-–|")
    elif title and "playtomic" not in title.lower():
        club_name = re.split(r"[•|–\-:]", title)[0].strip()
    if not club_name:
        club_name = "Playtomic Club"

    # Strip trailing date/time fragments from club_name if captured
    club_name = re.sub(
        r"\b(heute|morgen|today|tomorrow|am\s+\d{1,2}\.\d{1,2}\.?)\b.*$",
        "",
        club_name,
        flags=re.IGNORECASE,
    ).strip(" .,:;-–|") or "Playtomic Club"

    # Extract level range
    min_rating: float | None = None
    max_rating: float | None = None
    lvl_match = _LEVEL_RANGE_RE.search(full_text)
    if lvl_match:
        min_rating = float(lvl_match.group(1).replace(",", "."))
        max_rating = float(lvl_match.group(2).replace(",", "."))

    match_type = "all"
    if "competitive" in lower_text or "rangliste" in lower_text:
        match_type = "competitive"
    elif "friendly" in lower_text or "freundschaft" in lower_text:
        match_type = "friendly"

    digest = hashlib.sha1(
        f"{club_name.lower()}|{local_start.strftime('%Y-%m-%dT%H:%M')}".encode()
    ).hexdigest()[:12]

    return ParsedMatch(
        match_id=f"pt_{digest}",
        provider="playtomic",
        start_utc=start_utc,
        local_start=local_start,
        local_end=local_end,
        duration_minutes=duration_minutes,
        location_id=f"pt_{club_name.lower().replace(' ', '_')}",
        location_name=club_name,
        court="Playtomic",
        court_type="",
        is_open_match=True,
        split_by=4,
        joined_count=1,
        open_spots=1,
        players=[],
        match_type=match_type,
        min_rating=min_rating,
        max_rating=max_rating,
        price="",
        status="open",
        in_past=False,
        is_cancelled=False,
        is_disabled=False,
        join_url=deep_link,
    )


def _time_in_window(target: time, start_t: time, end_t: time) -> bool:
    t_hm = (target.hour, target.minute)
    s_hm = (start_t.hour, start_t.minute)
    e_hm = (end_t.hour, end_t.minute)
    if s_hm <= e_hm:
        return s_hm <= t_hm <= e_hm
    return t_hm >= s_hm or t_hm <= e_hm


def matches_filter(
    match: ParsedMatch,
    config: FilterConfig,
    now_utc: datetime,
) -> bool:
    """Check whether a parsed match satisfies all geo, level, and schedule filters."""
    if match.is_cancelled or match.is_disabled or match.in_past:
        return False
    if match.start_utc <= now_utc:
        return False
    if not match.is_open_match or match.open_spots < config.min_open_spots:
        return False

    # Location & Distance check
    if match.provider == "bookaball" and config.location_selection_mode == "selected_only":
        if config.location_ids and match.location_id:
            if match.location_id not in config.location_ids:
                return False

    apply_distance = (
        config.location_selection_mode == "auto_nearby"
        or match.provider == "playtomic"
        or config.distance_filter_mode != "manual_only"
    )
    if apply_distance:
        dist_obj = (
            ClubDistance(
                lat=0.0,
                lon=0.0,
                air_km=match.air_distance_km,
                drive_minutes=match.drive_minutes,
                drive_road_km=match.drive_road_km or match.air_distance_km,
                is_estimated=match.drive_is_estimated,
            )
            if (match.drive_minutes is not None and match.air_distance_km is not None)
            else None
        )
        if not passes_distance_filter(
            dist_obj,
            mode=config.distance_filter_mode,
            max_drive_minutes=config.max_drive_minutes,
            max_radius_km=config.max_radius_km,
            allow_unknown=config.allow_unknown_distance,
        ):
            return False

    if config.max_days_ahead > 0:
        local_now = now_utc.astimezone(match.local_start.tzinfo)
        delta_days = (match.local_start.date() - local_now.date()).days
        if delta_days > config.max_days_ahead:
            return False

    if config.match_type in ("competitive", "friendly"):
        if match.match_type != config.match_type:
            return False

    if match.min_rating is not None and config.player_level < match.min_rating - 1e-6:
        return False
    if match.max_rating is not None and config.player_level > match.max_rating + 1e-6:
        return False

    day_key = WEEKDAYS[match.local_start.weekday()]
    if day_key not in config.active_days:
        return False

    if config.use_per_day_times and day_key in config.per_day_times:
        start_str, end_str = config.per_day_times[day_key]
    else:
        start_str, end_str = config.default_start_time, config.default_end_time

    return _time_in_window(
        match.local_start.time(), parse_hm_time(start_str), parse_hm_time(end_str)
    )


def format_schedule_summary(config: FilterConfig) -> str:
    """Build a readable German summary of active weekdays and time windows."""
    if not config.active_days:
        return "Keine Tage aktiv"

    if not config.use_per_day_times:
        s = parse_hm_time(config.default_start_time).strftime("%H:%M")
        e = parse_hm_time(config.default_end_time).strftime("%H:%M")
        days = ", ".join(
            WEEKDAY_SHORT_DE[WEEKDAYS.index(d)].rstrip(".")
            for d in WEEKDAYS
            if d in config.active_days
        )
        return f"{days}: {s}–{e} Uhr"

    parts: list[str] = []
    for idx, day_key in enumerate(WEEKDAYS):
        if day_key not in config.active_days:
            continue
        s_raw, e_raw = config.per_day_times.get(
            day_key, (config.default_start_time, config.default_end_time)
        )
        s = parse_hm_time(s_raw).strftime("%H:%M")
        e = parse_hm_time(e_raw).strftime("%H:%M")
        parts.append(f"{WEEKDAY_SHORT_DE[idx].rstrip('.')} {s}–{e}")
    return " | ".join(parts)


def format_distance_filter_summary(config: FilterConfig) -> str:
    """Build a readable German summary of the active distance/driving-time filter."""
    mode = config.distance_filter_mode
    if mode == "drive_time":
        return f"Max. {round(config.max_drive_minutes)} Min. Fahrzeit (OSRM)"
    if mode == "radius_km":
        return f"Max. {round(config.max_radius_km)} km Luftlinie"
    if mode == "both":
        return f"Max. {round(config.max_drive_minutes)} Min. & {round(config.max_radius_km)} km"
    return "Nur manuell ausgewählte Standorte"


def format_push_notification(match: ParsedMatch) -> tuple[str, str]:
    """Return (title, message) for a Home Assistant mobile push notification."""
    title = (
        f"🎾 [{match.provider_label}] {match.local_date_label_de}, "
        f"{match.local_start.strftime('%H:%M')} Uhr"
    )
    players_str = ", ".join(match.players) if match.players else "Noch keine"
    court_info = (
        f"{match.court} ({match.court_type})" if match.court_type else match.court
    )
    lines = [
        f"📍 {match.location_name} – {court_info}",
    ]
    if match.distance_label_de:
        lines.append(f"🚗 {match.distance_label_de}")
    lines.extend(
        [
            f"🕒 {match.local_time_range_label} ({match.duration_minutes} Min.)",
            f"📊 Level {match.level_range_label} • {match.match_type_label_de}",
            f"👥 {match.open_spots}/{match.split_by} Plätze frei • Mitspieler: {players_str}",
        ]
    )
    if match.price:
        lines.append(f"💶 {match.price}")
    return title, "\n".join(lines)


def format_email_notification(
    matches: list[ParsedMatch],
    is_test: bool = False,
) -> tuple[str, str, str]:
    """Return (subject, plain_text_body, html_body) for one or more new matches."""
    prefix = "[TEST] " if is_test else ""
    if len(matches) == 1:
        m = matches[0]
        subject = (
            f"{prefix}🎾 PadelRadar [{m.provider_label}]: {m.location_name} – "
            f"{m.local_date_label_de}, {m.local_start.strftime('%H:%M')} Uhr"
        )
    else:
        loc_names = sorted({m.location_name for m in matches})
        subject = f"{prefix}🎾 PadelRadar: {len(matches)} neue Open Matches ({', '.join(loc_names)})"

    plain_blocks: list[str] = []
    html_cards: list[str] = []

    for m in matches:
        players_str = ", ".join(m.players) if m.players else "Noch keine"
        court_info = f"{m.court} ({m.court_type})" if m.court_type else m.court
        plain_lines = [
            f"Plattform: {m.provider_label}",
            f"Standort: {m.location_name} – {court_info}",
        ]
        if m.distance_label_de:
            plain_lines.append(f"Anfahrt: {m.distance_label_de}")
        plain_lines.extend(
            [
                f"Datum & Zeit: {m.local_date_label_de}, {m.local_time_range_label} ({m.duration_minutes} Min.)",
                f"Level: {m.level_range_label} ({m.match_type_label_de})",
                f"Freie Plätze: {m.open_spots} von {m.split_by} (Mitspieler: {players_str})",
                *([f"Preis: {m.price}"] if m.price else []),
                f"Direkt öffnen: {m.join_url}",
            ]
        )
        plain_blocks.append("\n".join(plain_lines))

        badge_bg = "#0284c7" if m.provider == "bookaball" else "#16a34a"
        dist_row = (
            f"<tr><td style='padding:4px 0;color:#64748b;'>Anfahrt</td>"
            f"<td style='padding:4px 0;font-weight:600;'>{html.escape(m.distance_label_de)}</td></tr>"
            if m.distance_label_de
            else ""
        )
        price_row = (
            f"<tr><td style='padding:4px 0;color:#64748b;'>Preis</td>"
            f"<td style='padding:4px 0;font-weight:600;'>{html.escape(m.price)}</td></tr>"
            if m.price
            else ""
        )
        cta_text = (
            "Match in Playtomic öffnen"
            if m.provider == "playtomic"
            else "Match in Bookaball öffnen"
        )
        html_cards.append(
            f"""
            <div style="border:1px solid #e2e8f0;border-radius:12px;padding:16px;margin-bottom:16px;background:#ffffff;">
              <div style="margin-bottom:8px;">
                <span style="display:inline-block;background:{badge_bg};color:#ffffff;font-size:11px;font-weight:700;padding:2px 8px;border-radius:999px;margin-right:8px;vertical-align:middle;">
                  {html.escape(m.provider_label)}
                </span>
                <span style="font-size:16px;font-weight:700;color:#0f172a;vertical-align:middle;">
                  🎾 {html.escape(m.local_date_label_de)} • {html.escape(m.local_time_range_label)}
                </span>
              </div>
              <table style="width:100%;border-collapse:collapse;font-size:14px;color:#1e293b;">
                <tr>
                  <td style="padding:4px 0;color:#64748b;width:130px;">Standort</td>
                  <td style="padding:4px 0;font-weight:600;">{html.escape(m.location_name)} – {html.escape(court_info)}</td>
                </tr>
                {dist_row}
                <tr>
                  <td style="padding:4px 0;color:#64748b;">Level &amp; Modus</td>
                  <td style="padding:4px 0;font-weight:600;">{html.escape(m.level_range_label)} ({html.escape(m.match_type_label_de)})</td>
                </tr>
                <tr>
                  <td style="padding:4px 0;color:#64748b;">Freie Plätze</td>
                  <td style="padding:4px 0;font-weight:600;">{m.open_spots} von {m.split_by} frei</td>
                </tr>
                <tr>
                  <td style="padding:4px 0;color:#64748b;">Mitspieler</td>
                  <td style="padding:4px 0;">{html.escape(players_str)}</td>
                </tr>
                {price_row}
              </table>
              <div style="margin-top:14px;">
                <a href="{html.escape(m.join_url)}"
                   style="display:inline-block;background:#0ea5e9;color:#ffffff;text-decoration:none;font-weight:600;padding:10px 16px;border-radius:8px;font-size:14px;">
                  {cta_text}
                </a>
              </div>
            </div>
            """.strip()
        )

    header_note = "Dies ist eine Test-Benachrichtigung.\n\n" if is_test else ""
    plain_body = header_note + "\n\n---\n\n".join(plain_blocks)
    html_header_note = (
        "<p style='color:#0284c7;font-weight:600;'>Dies ist eine Test-Benachrichtigung.</p>"
        if is_test
        else ""
    )
    html_body = f"""<!DOCTYPE html>
<html lang="de">
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#f8fafc;padding:20px;color:#0f172a;">
  <div style="max-width:600px;margin:0 auto;">
    <h2 style="margin:0 0 12px 0;font-size:20px;">PadelRadar – Neues Open Match</h2>
    {html_header_note}
    {''.join(html_cards)}
    <p style="font-size:12px;color:#94a3b8;">Gesendet von deiner Home Assistant Integration „PadelRadar“.</p>
  </div>
</body>
</html>"""
    return subject, plain_body, html_body
