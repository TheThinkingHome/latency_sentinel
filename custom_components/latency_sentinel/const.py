# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/const.py, Version: 0.0.9 (2026-12-22)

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

# Today's stalls listed one by one in the diagnostics download, the
# newest (rule LOOP-07).
STALLS_KEPT_PER_DAY: Final = 200
# Today's stalls held in memory, so a run or a command late in a busy day
# is still judged against them; past this the oldest go, the newest are
# held, and every stall is still counted and written (rule LOOP-07).
STALLS_HELD_PER_DAY: Final = 5000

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

# The budget: the processor time Latency Sentinel may use, in seconds an
# hour, and its range on the settings screen (rule BUD-01).
CONF_BUDGET_SECONDS: Final = "budget_seconds_per_hour"
DEFAULT_BUDGET_SECONDS: Final = 20
BUDGET_SECONDS_RANGE: Final = (5, 120)

# The kinds of detection kept at full detail, the settings checklist;
# a kind not ticked gives way first (rule BUD-03).
CONF_FULL_DETAIL: Final = "full_detail"
DETECTION_STALLS: Final = "stalls"
DETECTION_AUTOMATIONS: Final = "automations"
DETECTION_OUTLINE: Final = "outline"
# The built-in order within one priority: the first gives way first. The
# stall outline describes stalls, so it gives way before them and after
# automation timing (rule BUD-11).
DETECTION_KINDS: Final = (DETECTION_AUTOMATIONS, DETECTION_OUTLINE, DETECTION_STALLS)
# The order the checklist shows them in.
DETECTION_KINDS_SHOWN: Final = (DETECTION_STALLS, DETECTION_AUTOMATIONS, DETECTION_OUTLINE)
# The stall outline starts unticked (rule BUD-03).
DEFAULT_FULL_DETAIL: Final = [DETECTION_AUTOMATIONS, DETECTION_STALLS]

# The stall outline (rule CAUSE-11): whether it is kept, the setting
# (rule CFG-07), and how the budget leaves it: each step timed, the
# stall's stack sampled, or none (rule BUD-11).
CONF_STALL_OUTLINE: Final = "stall_outline"
DEFAULT_STALL_OUTLINE: Final = True

# Each device's and each automation's alert floor is its longest normal
# time and a grace on top, from a curve through two settings, as Device
# Sentinel's freeze window is (rules NOTE-04, CFG-08): delta-low, the
# grace a fast one gets, and delta-high, the grace a slow one gets. Each
# is pinned at a reference time; between them the curve sets the grace,
# and the two are also its floor and ceiling. Each: key, default, range
# and step, in seconds.
CONF_AUTOMATION_DELTA_LOW: Final = "automation_delta_low"
CONF_AUTOMATION_DELTA_HIGH: Final = "automation_delta_high"
CONF_DEVICE_DELTA_LOW: Final = "device_delta_low"
CONF_DEVICE_DELTA_HIGH: Final = "device_delta_high"
DELTAS: Final = {
    CONF_AUTOMATION_DELTA_LOW: (0.5, (0.1, 2.0), 0.1),
    CONF_AUTOMATION_DELTA_HIGH: (30.0, (5.0, 120.0), 5.0),
    CONF_DEVICE_DELTA_LOW: (0.3, (0.1, 1.0), 0.05),
    CONF_DEVICE_DELTA_HIGH: (5.0, (1.0, 30.0), 1.0),
}
# The reference times the deltas are pinned at: a fast and a slow
# automation, a fast and a slow device.
AUTOMATION_REFERENCES: Final = (0.1, 60.0)
DEVICE_REFERENCES: Final = (0.1, 10.0)
OUTLINE_KIND: Final = DETECTION_OUTLINE
OUTLINE_TIMED: Final = "timed"
OUTLINE_SAMPLED: Final = "sampled"
OUTLINE_OFF: Final = "off"

# How much automation and script timing the budget leaves (rule BUD-05).
AUTOMATIONS_FULL: Final = "full"
AUTOMATIONS_STALLED_ONLY: Final = "stalled runs only"
AUTOMATIONS_PAUSED: Final = "paused"

# The dashboard (rules DASH-01, DASH-05): its sidebar address, the
# page's element, where its file is served, and the hash of the file
# served this run.
PANEL_URL_PATH: Final = "latency-sentinel"
PANEL_ELEMENT: Final = "latency-sentinel-panel"
PANEL_STATIC_ROOT: Final = "/latency_sentinel_panel"
DATA_PANEL_FILE: Final = f"{DOMAIN}_panel_file"

# The dashboard's change marker is sent at most this often, so a burst of
# stalls is one message to each open page (rule DASH-10).
CHANGE_COALESCE_SECONDS: Final = 1.0

# A release's notes, linked from the dashboard's footer (rule DASH-12).
RELEASE_NOTES_URL: Final = "https://github.com/TheThinkingHome/latency_sentinel/releases/tag/{version}"

# Where a user reports something Latency Sentinel could not read inside
# Home Assistant (rules AUTO-10, LOOP-12).
ISSUES_URL: Final = "https://github.com/TheThinkingHome/latency_sentinel/issues"

# The card in Settings when the recorder stops recording (rule LOOP-14),
# and Home Assistant's page about the recorder.
RECORDER_STOPPED_ISSUE: Final = "recorder_stopped"
RECORDER_DOCS_URL: Final = "https://www.home-assistant.io/integrations/recorder/"
