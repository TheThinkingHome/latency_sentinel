# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/__init__.py, Version: 0.0.0 (2026-11-30)

"""Latency Sentinel: reports when Home Assistant or an automation is slow.

This is the shell the measuring is built into. It sets up and unloads
cleanly and does nothing else yet, so the test environment has a real
integration to load on each Home Assistant it supports
(rule REL-01).
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Latency Sentinel from its one config entry."""
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload Latency Sentinel; there is nothing running to stop yet."""
    return True
