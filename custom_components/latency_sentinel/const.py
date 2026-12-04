# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/const.py, Version: 0.0.3 (2026-12-04)

"""Names and limits Latency Sentinel uses in more than one place."""

from __future__ import annotations

import logging
from typing import Final

DOMAIN: Final = "latency_sentinel"
NAME: Final = "Latency Sentinel"
MANUFACTURER: Final = "The Thinking Home"

LOGGER: Final = logging.getLogger(__package__)

# One check a second (rule LOOP-01).
CHECK_INTERVAL_SECONDS: Final = 1.0

# A check this late or later is recorded as a stall; provisional until
# real houses show the spread of lateness (rule LOOP-03).
STALL_FLOOR_SECONDS: Final = 0.1

# The upper edge of each range of lateness every check is counted in,
# in seconds; the last range is open (rule LOOP-03).
LATENESS_RANGE_EDGES: Final = (0.001, 0.010, 0.050, 0.100, 0.250, 0.500, 1.0, 2.0, 5.0)
LATENESS_RANGE_NAMES: Final = (
    "under 1 ms",
    "1 to 10 ms",
    "10 to 50 ms",
    "50 to 100 ms",
    "100 to 250 ms",
    "250 to 500 ms",
    "0.5 to 1 s",
    "1 to 2 s",
    "2 to 5 s",
    "5 s or more",
)

# Stalls listed one by one for today; past this they are only counted
# (rule LOOP-07).
STALLS_KEPT_PER_DAY: Final = 200

# The Storage Write Interval: Device Sentinel's name and key, with a
# shorter range than Device Sentinel's, since a write here is small
# (rule CFG-05).
CONF_STORAGE_WRITE_MINUTES: Final = "storage_write_minutes"
DEFAULT_STORAGE_WRITE_MINUTES: Final = 5
STORAGE_WRITE_MINUTES_RANGE: Final = (1, 20)

# The signal the sensors listen on, sent only when a stall is recorded,
# at midnight, and when monitoring starts or stops (rule CFG-03).
SIGNAL_UPDATED: Final = f"{DOMAIN}_updated"
# Sent only when a run delayed by a stall, or causing one, is found, so
# only the sensor that shows them redraws (rule AUTO-07).
SIGNAL_AUTOMATION_STALLED: Final = f"{DOMAIN}_automation_stalled"
