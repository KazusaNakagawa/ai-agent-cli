"""Apply the time zone chosen in the Web UI to this process (#657).

Dates all over the app come from the local clock, and a container's clock is
UTC. Setting ``TZ`` moves every ``date.today()`` here and in child processes.
"""
import os
import time
import zoneinfo
from datetime import datetime, timedelta

from src import state as state_mod

# What the process started with, so "follow the system" can restore it.
_ORIGINAL_TZ = os.environ.get("TZ")


def _clock_is_utc() -> bool:
    # January and July: a zone at offset zero for only part of the year is not UTC.
    year = datetime.now().year
    return all(datetime(year, month, 1).astimezone().utcoffset() == timedelta(0) for month in (1, 7))


# Judged before any saved zone is applied.
SYSTEM_IS_UTC = _clock_is_utc()


def is_valid(name: str) -> bool:
    return name in zoneinfo.available_timezones()


def apply(name: str | None) -> None:
    """Use zone ``name``; None or "" goes back to the system's."""
    zone = name or _ORIGINAL_TZ
    if zone is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = zone
    if hasattr(time, "tzset"):
        time.tzset()


def apply_saved() -> None:
    """Apply the stored zone, if any. Never stops the app from starting."""
    try:
        name = state_mod.read_state().timezone
    except (OSError, ValueError, AttributeError):
        # The command that needs state.json reports what is wrong with it.
        return
    if name and is_valid(name):
        apply(name)
