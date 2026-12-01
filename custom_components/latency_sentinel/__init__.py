# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/__init__.py, Version: 0.0.1 (2026-12-01)

"""Latency Sentinel: reports when Home Assistant or an automation is slow.

Setting up creates the watch and its entities. The Monitoring switch,
not setup, starts the watch, so a switch left off stays off across a
restart (rule CFG-02). Unloading stops it, leaving nothing scheduled
or listening (rule LOOP-06).
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .loop_watch import LoopWatch

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.SWITCH]

type LatencySentinelConfigEntry = ConfigEntry[LoopWatch]


async def async_setup_entry(hass: HomeAssistant, entry: LatencySentinelConfigEntry) -> bool:
    """Set up Latency Sentinel from its one config entry."""
    entry.runtime_data = LoopWatch(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LatencySentinelConfigEntry) -> bool:
    """Stop watching and unload the entities."""
    entry.runtime_data.stop()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
