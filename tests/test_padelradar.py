"""Unit tests for PadelRadar catalog, geo/OSRM routing, Bookaball & Playtomic matcher."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys
import types
import unittest

PKG_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "padelradar"

# Create a synthetic package so relative imports (.catalog, .geo) work without homeassistant
pkg = types.ModuleType("padelradar")
pkg.__path__ = [str(PKG_DIR)]
sys.modules["padelradar"] = pkg


def _load_submodule(name: str):
    spec = importlib.util.spec_from_file_location(
        f"padelradar.{name}", PKG_DIR / f"{name}.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"padelradar.{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


catalog = _load_submodule("catalog")
geo = _load_submodule("geo")
matcher = _load_submodule("matcher")

BASE_URL = "https://thepadellersdeutschland.bookaball.com"
NOW_UTC = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)
CET = timezone(timedelta(hours=1), "CET")


def _sample_raw_bookaball_match(
    *,
    match_id: int = 3660574,
    start_utc: str = "2026-12-21T18:30:00.000000Z",  # 19:30 CET
    location_id: int = 131,
    location_name: str = "The Padellers Troisdorf",
    paid_count: int = 2,
    split_by: int = 4,
    min_rating: float | None = 0.5,
    max_rating: float | None = 1.5,
    match_type: str = "competitive",
    status: str = "partially_completed",
) -> dict:
    payments = [
        {
            "userId": idx + 1,
            "name": f"Spieler {idx + 1}",
            "paid": 1,
            "userRating": {"bb": {"rating": 1.0, "verified": False}},
        }
        for idx in range(paid_count)
    ]
    rr = (
        {
            "matchType": match_type,
            "minRating": min_rating,
            "maxRating": max_rating,
            "ratingStep": 0.5,
        }
        if (min_rating is not None or max_rating is not None or match_type != "all")
        else None
    )
    return {
        "id": match_id,
        "type": "booking",
        "startDateTime": start_utc,
        "duration": 90,
        "court": "Court 2",
        "courtType": "Indoor",
        "orderTotal": "€ 14,-",
        "status": status,
        "inPast": False,
        "isCancelled": False,
        "isDisabled": False,
        "location": {"name": location_name, "city": "Troisdorf"},
        "courts": [{"id": 10, "location_id": location_id, "name": "Court 2"}],
        "sharedPayment": {
            "isOpenMatch": True,
            "splitBy": split_by,
            "payments": payments,
        },
        "ratingRestriction": rr,
    }


class TestPadelRadarGeoAndCatalog(unittest.TestCase):
    """Tests for German club catalog, Haversine, OSRM parsing, and distance modes."""

    def test_catalog_lookup(self) -> None:
        coords = catalog.lookup_known_club_coords("The Padellers Troisdorf")
        self.assertIsNotNone(coords)
        assert coords is not None
        self.assertAlmostEqual(coords[0], 50.8105, places=3)

    def test_osrm_table_parsing_and_rhine_scenario(self) -> None:
        origin = (50.8167, 7.1556)  # Troisdorf
        dests = [(50.7374, 7.0982), (50.9375, 6.9603)]
        payload = {
            "code": "Ok",
            "durations": [[1860.0, 840.0]],  # 31 min, 14 min
            "distances": [[7000.0, 17000.0]],  # 7 km, 17 km
        }
        dists = geo.parse_osrm_table_response(payload, origin, dests)
        self.assertEqual(len(dists), 2)
        self.assertAlmostEqual(dists[0].drive_minutes, 31.0)
        self.assertAlmostEqual(dists[0].drive_road_km, 7.0)
        self.assertAlmostEqual(dists[1].drive_minutes, 14.0)
        self.assertAlmostEqual(dists[1].drive_road_km, 17.0)

        # Rhine river scenario: 7 km air but 31 min drive -> excluded under 20 min
        # 17 km road but 14 min highway -> included under 20 min
        slow_close = geo.ClubDistance(50.73, 7.09, air_km=7.0, drive_minutes=31.0, drive_road_km=19.0)
        fast_highway = geo.ClubDistance(50.93, 6.96, air_km=17.0, drive_minutes=14.0, drive_road_km=18.5)

        self.assertFalse(geo.passes_distance_filter(slow_close, "drive_time", 20, 15))
        self.assertTrue(geo.passes_distance_filter(fast_highway, "drive_time", 20, 15))

        # Under radius_km=15, slow_close passes and fast_highway fails
        self.assertTrue(geo.passes_distance_filter(slow_close, "radius_km", 20, 15))
        self.assertFalse(geo.passes_distance_filter(fast_highway, "radius_km", 20, 15))

        # Under 'both' (20 min AND 18 km), neither passes if one exceeds
        self.assertFalse(geo.passes_distance_filter(slow_close, "both", 20, 18))
        self.assertTrue(geo.passes_distance_filter(fast_highway, "both", 20, 18))


class TestPadelRadarMatcher(unittest.TestCase):
    """Tests for Bookaball + Playtomic parsing, schedule filtering, and formatting."""

    def test_bookaball_parsing_and_full_exclusion(self) -> None:
        m_open = matcher.parse_bookaball_match(
            _sample_raw_bookaball_match(paid_count=2), BASE_URL, tz_name=CET
        )
        assert m_open is not None
        self.assertEqual(m_open.match_id, "bb_3660574")
        self.assertEqual(m_open.open_spots, 2)
        self.assertEqual(m_open.local_start.hour, 19)
        self.assertEqual(m_open.local_start.minute, 30)

        m_full = matcher.parse_bookaball_match(
            _sample_raw_bookaball_match(paid_count=4, status="completed"),
            BASE_URL,
            tz_name=CET,
        )
        assert m_full is not None
        self.assertFalse(matcher.matches_filter(m_full, matcher.FilterConfig(), NOW_UTC))

    def test_per_day_schedule_and_level_1(self) -> None:
        cfg = matcher.FilterConfig(
            player_level=1.0,
            active_days=("mon", "sat"),
            use_per_day_times=True,
            per_day_times={
                "mon": ("19:30:00", "23:59:00"),
                "sat": ("09:00:00", "18:00:00"),
            },
        )
        # Monday 19:30 CET, level 0.5-1.5 -> OK
        m_mon = matcher.parse_bookaball_match(
            _sample_raw_bookaball_match(start_utc="2026-12-21T18:30:00.000000Z"),
            BASE_URL,
            tz_name=CET,
        )
        assert m_mon is not None
        self.assertTrue(matcher.matches_filter(m_mon, cfg, NOW_UTC))

        # Level 1.5-3.0 -> excluded for player_level=1.0
        m_lvl = matcher.parse_bookaball_match(
            _sample_raw_bookaball_match(
                start_utc="2026-12-21T18:30:00.000000Z",
                min_rating=1.5,
                max_rating=3.0,
            ),
            BASE_URL,
            tz_name=CET,
        )
        assert m_lvl is not None
        self.assertFalse(matcher.matches_filter(m_lvl, cfg, NOW_UTC))

    def test_playtomic_notification_parsing_dedup_and_filters(self) -> None:
        # German notification
        m_de = matcher.parse_playtomic_notification(
            title="Offenes Spiel bei KKHT Schwarz-Weiß Köln",
            body="Morgen 20:00–21:30 Uhr • Level 0.5 - 2.0 • Competitive",
            now_utc=NOW_UTC,
            tz_name=CET,
        )
        assert m_de is not None
        self.assertEqual(m_de.provider, "playtomic")
        self.assertEqual(m_de.location_name, "KKHT Schwarz-Weiß Köln")
        self.assertEqual(m_de.local_start.hour, 20)
        self.assertEqual(m_de.duration_minutes, 90)
        self.assertEqual(m_de.min_rating, 0.5)
        self.assertEqual(m_de.max_rating, 2.0)
        self.assertEqual(m_de.match_type, "competitive")

        # Duplicate notification on second phone produces identical match_id
        m_de_phone2 = matcher.parse_playtomic_notification(
            title="Offenes Spiel bei KKHT Schwarz-Weiß Köln",
            body="Morgen 20:00–21:30 Uhr • Level 0.5 - 2.0",
            now_utc=NOW_UTC,
            tz_name=CET,
        )
        assert m_de_phone2 is not None
        self.assertEqual(m_de.match_id, m_de_phone2.match_id)

        # Chat notification must be ignored
        m_chat = matcher.parse_playtomic_notification(
            title="Neue Nachricht von Max",
            body="Bis um 20:00!",
            now_utc=NOW_UTC,
            tz_name=CET,
        )
        self.assertIsNone(m_chat)

        # Apply driving time & 19:30 filter
        cfg = matcher.FilterConfig(
            distance_filter_mode="drive_time",
            max_drive_minutes=20.0,
            player_level=1.0,
            default_start_time="19:30:00",
            default_end_time="23:59:00",
        )
        m_close = matcher.with_distance(
            m_de,
            geo.ClubDistance(50.89, 6.96, air_km=16.0, drive_minutes=18.0, drive_road_km=21.0),
        )
        self.assertTrue(matcher.matches_filter(m_close, cfg, NOW_UTC))

        m_far = matcher.with_distance(
            m_de,
            geo.ClubDistance(50.89, 6.96, air_km=16.0, drive_minutes=28.0, drive_road_km=25.0),
        )
        self.assertFalse(matcher.matches_filter(m_far, cfg, NOW_UTC))

    def test_push_and_email_formatting_with_distance(self) -> None:
        m = matcher.parse_bookaball_match(
            _sample_raw_bookaball_match(), BASE_URL, tz_name=CET
        )
        assert m is not None
        m = matcher.with_distance(
            m,
            geo.ClubDistance(50.81, 7.13, air_km=8.4, drive_minutes=11.0, drive_road_km=9.2),
        )
        title, msg = matcher.format_push_notification(m)
        self.assertIn("[Bookaball]", title)
        self.assertIn("ca. 11 Min.", msg)

        subj, plain, html_body = matcher.format_email_notification([m])
        self.assertIn("PadelRadar [Bookaball]", subj)
        self.assertIn("ca. 11 Min. (9,2 km)", plain)
        self.assertIn("Match in Bookaball öffnen", html_body)

    def test_dec25_friendly_0_to_7_match_3681065(self) -> None:
        raw = {
            "id": 3681065,
            "type": "booking",
            "startDateTime": "2026-12-25T10:00:00.000000Z",
            "duration": 90,
            "court": "Court 3",
            "courtType": "Indoor",
            "orderTotal": "€ 10,50",
            "status": "partially_completed",
            "inPast": False,
            "isCancelled": False,
            "isDisabled": False,
            "location": {
                "address": "Mendener Str. 4",
                "city": "Troisdorf",
                "name": "The Padellers Troisdorf",
                "postcode": "53840",
            },
            "courts": [{"id": 759, "location_id": 131, "name": "Court 3"}],
            "sharedPayment": {
                "invites": [],
                "isOpenMatch": True,
                "payments": [
                    {
                        "name": "Lena Semertzidis",
                        "paid": 1,
                        "userId": 479242,
                        "userRating": {"bb": {"rating": 1.5, "verified": False}},
                    },
                    {
                        "name": "Uwe Kelzenberg",
                        "paid": 1,
                        "userId": 495292,
                        "userRating": {"bb": {"rating": 1, "verified": False}},
                    },
                ],
                "splitBy": 4,
            },
            "ratingRestriction": {
                "matchType": "friendly",
                "maxRating": 7,
                "minRating": 0,
                "ratingStep": 0.5,
            },
        }
        m = matcher.parse_bookaball_match(raw, BASE_URL, tz_name=CET)
        assert m is not None
        m = matcher.with_distance(
            m,
            geo.ClubDistance(
                lat=50.8105,
                lon=7.1363,
                air_km=1.3,
                drive_minutes=3.9,
                drive_road_km=2.3,
                is_estimated=False,
            ),
        )
        self.assertEqual(m.open_spots, 2)
        self.assertEqual(m.min_rating, 0.0)
        self.assertEqual(m.max_rating, 7.0)
        self.assertEqual(m.local_start.hour, 11)
        self.assertEqual(m.local_start.minute, 0)

        cfg = matcher.FilterConfig(
            location_selection_mode="auto_nearby",
            distance_filter_mode="drive_time",
            max_drive_minutes=20.0,
            player_level=1.0,
            default_start_time="10:30:00",
            default_end_time="23:59:00",
        )
        self.assertTrue(matcher.matches_filter(m, cfg, NOW_UTC))


if __name__ == "__main__":
    unittest.main()
