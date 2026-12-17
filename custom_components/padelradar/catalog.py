"""Known German Bookaball providers and padel club coordinates for fast offline lookup."""

from __future__ import annotations

from typing import Any

BOOKABALL_PROVIDERS: dict[str, dict[str, str]] = {
    "thepadellersdeutschland": {
        "name": "The Padellers Deutschland",
        "base_url": "https://thepadellersdeutschland.bookaball.com",
    },
    "padelarea": {
        "name": "Padel Area",
        "base_url": "https://padelarea.bookaball.com",
    },
    "matchcenter": {
        "name": "Match Center (Filderstadt)",
        "base_url": "https://matchcenter.bookaball.com",
    },
    "custom": {
        "name": "Eigene Bookaball-URL",
        "base_url": "",
    },
}

# Known German padel clubs (Bookaball + major Playtomic venues) for instant lookup
# before falling back to OpenStreetMap Nominatim geocoding.
KNOWN_GERMAN_CLUBS: list[dict[str, Any]] = [
    {
        "keywords": ("the padellers troisdorf", "padellers troisdorf"),
        "lat": 50.8105,
        "lon": 7.1363,
        "city": "Troisdorf",
    },
    {
        "keywords": ("the padellers essen", "padellers essen"),
        "lat": 51.4485,
        "lon": 6.9942,
        "city": "Essen",
    },
    {
        "keywords": ("the padellers dreieich", "padellers dreieich"),
        "lat": 50.0211,
        "lon": 8.6869,
        "city": "Dreieich",
    },
    {
        "keywords": ("the padellers herdecke", "padellers herdecke"),
        "lat": 51.3976,
        "lon": 7.4288,
        "city": "Herdecke",
    },
    {
        "keywords": ("the padellers kaltenkirchen", "padellers kaltenkirchen"),
        "lat": 53.8295,
        "lon": 9.9542,
        "city": "Kaltenkirchen",
    },
    {
        "keywords": ("the padellers mettmann", "padellers mettmann"),
        "lat": 51.2468,
        "lon": 6.9791,
        "city": "Mettmann",
    },
    {
        "keywords": ("padel area bochum", "padel area"),
        "lat": 51.4728,
        "lon": 7.2198,
        "city": "Bochum",
    },
    {
        "keywords": ("match center filderstadt", "match center"),
        "lat": 48.6753,
        "lon": 9.2169,
        "city": "Filderstadt",
    },
    {
        "keywords": ("kkht schwarz-weiß köln", "kkht schwarz-weiss köln", "kkht"),
        "lat": 50.8967,
        "lon": 6.9602,
        "city": "Köln",
    },
    {
        "keywords": ("padelbox köln-lövenich", "padelbox lövenich", "lövenich"),
        "lat": 50.9436,
        "lon": 6.8344,
        "city": "Köln",
    },
    {
        "keywords": ("padelbox köln-weiden", "padelbox weiden"),
        "lat": 50.9365,
        "lon": 6.8172,
        "city": "Köln",
    },
    {
        "keywords": ("padelcity köln", "walls köln", "walls"),
        "lat": 50.9781,
        "lon": 6.9985,
        "city": "Köln",
    },
    {
        "keywords": ("padel hürth", "hürth"),
        "lat": 50.8774,
        "lon": 6.8761,
        "city": "Hürth",
    },
    {
        "keywords": ("padel rösrath", "rösrath"),
        "lat": 50.8931,
        "lon": 7.1812,
        "city": "Rösrath",
    },
]


def lookup_known_club_coords(
    name: str, city: str = ""
) -> tuple[float, float] | None:
    """Look up known German club coordinates by normalized keyword match."""
    haystack = f"{name} {city}".strip().lower()
    if not haystack:
        return None

    best_match: tuple[int, tuple[float, float]] | None = None
    for entry in KNOWN_GERMAN_CLUBS:
        for kw in entry["keywords"]:
            if kw in haystack:
                score = len(kw)
                if best_match is None or score > best_match[0]:
                    best_match = (score, (float(entry["lat"]), float(entry["lon"])))
    return best_match[1] if best_match else None
