"""Global occasion presets and transport constants."""

from copy import deepcopy

TRANSPORT_MODES = ("car", "bike", "metro")

DEFAULT_CANDIDATE_TIMINGS = ["19:00", "19:30", "20:00"]

OCCASION_PRESETS = {
    "Christmas Eve": {
        "prefix": "xmas",
        "grace_period_mins": 15,
        "congestion_buffer_mins": 8,
    },
    "New Year's Eve": {
        "prefix": "nye",
        "grace_period_mins": 15,
        "congestion_buffer_mins": 12,
    },
    "Diwali": {
        "prefix": "diwali",
        "grace_period_mins": 20,
        "congestion_buffer_mins": 10,
    },
    "Dinner": {
        "prefix": "dinner",
        "grace_period_mins": 15,
        "congestion_buffer_mins": 0,
    },
}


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
