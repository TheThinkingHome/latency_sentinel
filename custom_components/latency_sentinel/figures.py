# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/figures.py, Version: 0.0.5 (2026-12-07)

"""The figures the dashboard shows, worked out in one place (rule
DASH-03).

The dashboard's commands only pass these on, and Device Sentinel will
ask for the same answers when it carries a Latency tab, so both always
agree. Anything read from the file is read in a worker thread, never on
the event loop.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.loader import IntegrationNotFound, async_get_integration

# The newest stalls the page lists; the figures count them all, so a
# house that stalls every few seconds still gets a page that opens
# quickly (rule DASH-03).
LISTED_AT_MOST = 500

if TYPE_CHECKING:
    from .loop_watch import LoopWatch

# Causes that are not an integration of their own, in the words the
# page shows (rule DASH-04).
NAMES_NOT_INTEGRATIONS = {
    "python": "Python, clearing out memory",
    "homeassistant": "Home Assistant",
    "another_thread": "Code outside the event loop",
    "unknown": "Not known",
}


async def async_names(hass: HomeAssistant, domains: set[str]) -> dict[str, str]:
    """Each cause's name as Home Assistant shows it: an integration's own
    name, or the words above. Names are looked up once and kept by Home
    Assistant, so this reads no file after the first time."""
    names: dict[str, str] = {}
    for domain in domains:
        if domain in NAMES_NOT_INTEGRATIONS:
            names[domain] = NAMES_NOT_INTEGRATIONS[domain]
            continue
        try:
            names[domain] = (await async_get_integration(hass, domain)).name
        except IntegrationNotFound:
            names[domain] = domain
    return names


async def async_today(hass: HomeAssistant, watch: LoopWatch) -> dict[str, Any]:
    """Today at a glance, then every stall today, newest first (rule
    DASH-03). The stalls are read from the file in a worker thread
    (rule DASH-02)."""
    stalls = await watch.async_stalls_today()
    domains = {stall.integration or "unknown" for stall in stalls}
    names = await async_names(hass, domains)
    running = [stall for stall in stalls if not stall.during_start_up]
    budget = watch.budget
    used = budget.used_percent
    return {
        "monitoring": watch.monitoring,
        # Stalls while Home Assistant starts are counted apart, as on
        # the sensors (rule LOOP-04); the time held up and the longest
        # count only those after it.
        "stalls": len(running),
        "start_up_stalls": len(stalls) - len(running),
        "held_seconds": round(sum(stall.seconds for stall in running), 3),
        "longest_seconds": round(max((stall.seconds for stall in running), default=0.0), 3),
        "own_seconds_per_hour": (
            round(watch.processor_seconds_per_hour, 2) if watch.processor_seconds_per_hour is not None else None
        ),
        "budget_seconds_per_hour": budget.seconds_per_hour_allowed,
        "budget_used_percent": round(used, 1) if used is not None else None,
        "listed_at_most": LISTED_AT_MOST,
        "list": [
            {
                "ended": stall.ended_utc,
                "seconds": round(stall.seconds, 3),
                "during_start_up": stall.during_start_up,
                "cause": names[stall.integration or "unknown"],
                "library": stall.library,
                "look_seconds": stall.look_seconds,
            }
            for stall in reversed(stalls[-LISTED_AT_MOST:])
        ],
    }
