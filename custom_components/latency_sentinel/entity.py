# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/entity.py, Version: 0.0.1 (2026-12-01)

"""What every Latency Sentinel entity shares: one service device."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, MANUFACTURER, NAME
from .loop_watch import LoopWatch


class LatencySentinelEntity(Entity):
    """An entity named under the "Latency Sentinel" device (rule CFG-01)."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, watch: LoopWatch, entry_id: str, key: str, version: str) -> None:
        """Name the entity by its key, under the one device."""
        self.watch = watch
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name=NAME,
            manufacturer=MANUFACTURER,
            entry_type=DeviceEntryType.SERVICE,
            sw_version=version,
        )
