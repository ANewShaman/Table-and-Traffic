"""Bengaluru zones, car/metro travel matrices, and occasion congestion presets."""

from copy import deepcopy

BENGALURU_ZONES = [
    "Church Street",
    "Indiranagar",
    "Koramangala",
    "Jayanagar",
    "HSR Layout",
    "Whitefield",
    "Hebbal",
]

TRANSPORT_MODES = ("car", "bike", "metro")

DEFAULT_CANDIDATE_TIMINGS = ["19:00", "19:30", "20:00"]

BASE_TRAVEL_TIME_MINUTES = {
    "Church Street": {
        "Church Street": 8,
        "Indiranagar": 20,
        "Koramangala": 24,
        "Jayanagar": 23,
        "HSR Layout": 31,
        "Whitefield": 45,
        "Hebbal": 30,
    },
    "Indiranagar": {
        "Church Street": 20,
        "Indiranagar": 8,
        "Koramangala": 18,
        "Jayanagar": 28,
        "HSR Layout": 24,
        "Whitefield": 32,
        "Hebbal": 31,
    },
    "Koramangala": {
        "Church Street": 24,
        "Indiranagar": 18,
        "Koramangala": 8,
        "Jayanagar": 17,
        "HSR Layout": 15,
        "Whitefield": 40,
        "Hebbal": 42,
    },
    "Jayanagar": {
        "Church Street": 23,
        "Indiranagar": 28,
        "Koramangala": 17,
        "Jayanagar": 8,
        "HSR Layout": 21,
        "Whitefield": 48,
        "Hebbal": 40,
    },
    "HSR Layout": {
        "Church Street": 31,
        "Indiranagar": 24,
        "Koramangala": 15,
        "Jayanagar": 21,
        "HSR Layout": 8,
        "Whitefield": 36,
        "Hebbal": 46,
    },
    "Whitefield": {
        "Church Street": 45,
        "Indiranagar": 32,
        "Koramangala": 40,
        "Jayanagar": 48,
        "HSR Layout": 36,
        "Whitefield": 8,
        "Hebbal": 44,
    },
    "Hebbal": {
        "Church Street": 30,
        "Indiranagar": 31,
        "Koramangala": 42,
        "Jayanagar": 40,
        "HSR Layout": 46,
        "Whitefield": 44,
        "Hebbal": 8,
    },
}

METRO_TRAVEL_TIME_MINUTES = {
    "Church Street": {
        "Church Street": 6,
        "Indiranagar": 14,
        "Koramangala": 24,
        "Jayanagar": 18,
        "HSR Layout": 28,
        "Whitefield": 34,
        "Hebbal": 26,
    },
    "Indiranagar": {
        "Church Street": 14,
        "Indiranagar": 6,
        "Koramangala": 22,
        "Jayanagar": 24,
        "HSR Layout": 26,
        "Whitefield": 24,
        "Hebbal": 30,
    },
    "Koramangala": {
        "Church Street": 24,
        "Indiranagar": 22,
        "Koramangala": 6,
        "Jayanagar": 18,
        "HSR Layout": 14,
        "Whitefield": 36,
        "Hebbal": 36,
    },
    "Jayanagar": {
        "Church Street": 18,
        "Indiranagar": 24,
        "Koramangala": 18,
        "Jayanagar": 6,
        "HSR Layout": 22,
        "Whitefield": 40,
        "Hebbal": 32,
    },
    "HSR Layout": {
        "Church Street": 28,
        "Indiranagar": 26,
        "Koramangala": 14,
        "Jayanagar": 22,
        "HSR Layout": 6,
        "Whitefield": 34,
        "Hebbal": 38,
    },
    "Whitefield": {
        "Church Street": 34,
        "Indiranagar": 24,
        "Koramangala": 36,
        "Jayanagar": 40,
        "HSR Layout": 34,
        "Whitefield": 6,
        "Hebbal": 42,
    },
    "Hebbal": {
        "Church Street": 26,
        "Indiranagar": 30,
        "Koramangala": 36,
        "Jayanagar": 32,
        "HSR Layout": 38,
        "Whitefield": 42,
        "Hebbal": 6,
    },
}

DEFAULT_FESTIVE_CONGESTION_PENALTIES = {
    "Church Street": 10,
    "Indiranagar": 8,
    "Koramangala": 8,
    "Jayanagar": 5,
    "HSR Layout": 6,
    "Whitefield": 7,
    "Hebbal": 5,
}

OCCASION_PRESETS = {
    "Christmas Eve": {
        "prefix": "xmas",
        "grace_period_mins": 15,
        "penalty_overrides": {},
    },
    "New Year's Eve": {
        "prefix": "nye",
        "grace_period_mins": 15,
        "penalty_overrides": {
            "Church Street": 14,
            "Indiranagar": 12,
            "Koramangala": 12,
        },
    },
    "Diwali": {
        "prefix": "diwali",
        "grace_period_mins": 20,
        "penalty_overrides": {
            "Jayanagar": 10,
            "Koramangala": 10,
            "Church Street": 8,
        },
    },
    "Dinner": {
        "prefix": "dinner",
        "grace_period_mins": 15,
        "penalty_overrides": {},
    },
}


def get_zone_list():
    """Return a copy of supported Bengaluru zones."""
    zone_list = list(BENGALURU_ZONES)
    return zone_list


def get_occasion_presets():
    """Return a copy of supported occasion presets."""
    presets = deepcopy(OCCASION_PRESETS)
    return presets


def get_occasion_preset(occasion_name):
    """Return preset metadata for an occasion, falling back to Dinner."""
    cleaned_name = str(occasion_name or "").strip()
    if cleaned_name in OCCASION_PRESETS:
        return deepcopy(OCCASION_PRESETS[cleaned_name])
    return deepcopy(OCCASION_PRESETS["Dinner"])


def get_festive_penalties(overrides=None, occasion=None):
    """Return festive congestion penalties (in minutes), applying occasion and overrides."""
    penalties = deepcopy(DEFAULT_FESTIVE_CONGESTION_PENALTIES)
    if occasion:
        preset = get_occasion_preset(occasion)
        occasion_overrides = preset.get("penalty_overrides") or {}
        occasion_keys = list(occasion_overrides.keys())
        for i in range(len(occasion_keys)):
            zone_name = occasion_keys[i]
            if zone_name in penalties:
                penalties[zone_name] = max(0, int(occasion_overrides[zone_name]))

    if overrides:
        zone_keys = list(overrides.keys())
        for i in range(len(zone_keys)):
            zone_name = zone_keys[i]
            if zone_name in penalties:
                penalties[zone_name] = max(0, int(overrides[zone_name]))
    return penalties


def get_base_travel_time(origin_zone, destination_zone):
    """Return base car travel time in minutes between two valid Bengaluru zones."""
    if origin_zone not in BASE_TRAVEL_TIME_MINUTES:
        raise ValueError(f"Unknown origin zone: {origin_zone}")
    if destination_zone not in BASE_TRAVEL_TIME_MINUTES[origin_zone]:
        raise ValueError(f"Unknown destination zone: {destination_zone}")
    travel_minutes = BASE_TRAVEL_TIME_MINUTES[origin_zone][destination_zone]
    return travel_minutes


def get_metro_travel_time(origin_zone, destination_zone):
    """Return fixed metro travel time in minutes between two valid Bengaluru zones."""
    if origin_zone not in METRO_TRAVEL_TIME_MINUTES:
        raise ValueError(f"Unknown origin zone: {origin_zone}")
    if destination_zone not in METRO_TRAVEL_TIME_MINUTES[origin_zone]:
        raise ValueError(f"Unknown destination zone: {destination_zone}")
    metro_minutes = METRO_TRAVEL_TIME_MINUTES[origin_zone][destination_zone]
    return metro_minutes
