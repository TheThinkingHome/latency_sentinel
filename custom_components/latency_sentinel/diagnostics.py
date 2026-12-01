# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/diagnostics.py, Version: 0.0.1 (2026-12-01)

"""The diagnostics download: any question about a running Latency
Sentinel, and nothing that identifies a household (rule STOR-02).

Times are in UTC so the household's time zone stays out. The system
details are four fields chosen one by one from Home Assistant's own
system information, never the whole of it.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.system_info import async_get_system_info
from homeassistant.loader import async_get_integration

from . import LatencySentinelConfigEntry
from .const import CHECK_INTERVAL_SECONDS, DOMAIN, STALL_FLOOR_SECONDS, STALLS_KEPT_PER_DAY

SYSTEM_FIELDS = ("version", "installation_type", "arch", "python_version")


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LatencySentinelConfigEntry
) -> dict[str, Any]:
    """Return the record Latency Sentinel holds."""
    watch = entry.runtime_data
    system = await async_get_system_info(hass)
    integration = await async_get_integration(hass, DOMAIN)
    return {
        "latency_sentinel_version": str(integration.version),
        "home_assistant": {field: system.get(field) for field in SYSTEM_FIELDS},
        "monitoring": {
            "on": watch.monitoring,
            "since_utc": watch.monitoring_since.isoformat() if watch.monitoring_since else None,
            "check_interval_seconds": CHECK_INTERVAL_SECONDS,
            "stall_floor_seconds": STALL_FLOOR_SECONDS,
        },
        "since_monitoring_started": watch.since_start.as_dict(),
        "today": watch.today.as_dict(),
        "today_stalls": {
            "listed": len(watch.today_stalls),
            "kept_at_most": STALLS_KEPT_PER_DAY,
            "stalls": [
                {
                    "ended_utc": stall.ended.isoformat(),
                    "seconds": round(stall.seconds, 4),
                    "during_start_up": stall.during_start_up,
                }
                for stall in watch.today_stalls
            ],
        },
        "own_cost": watch.cost(),
    }
