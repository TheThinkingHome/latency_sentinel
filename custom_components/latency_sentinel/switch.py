# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/switch.py, Version: 0.0.5 (2026-12-07)

"""The Monitoring switch: all of Latency Sentinel's watching, on or off.

It is on at first install and keeps its state across a restart. A
person must be an administrator to switch it; an automation that runs
on its own carries no person and is allowed (rule CFG-02).
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.loader import async_get_integration

from . import LatencySentinelConfigEntry
from .const import DOMAIN
from .entity import LatencySentinelEntity
from .events import MONITORING_OFF, MONITORING_ON


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LatencySentinelConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the Monitoring switch."""
    version = str((await async_get_integration(hass, DOMAIN)).version)
    async_add_entities([MonitoringSwitch(entry.runtime_data, entry.entry_id, "monitoring", version)])


class MonitoringSwitch(LatencySentinelEntity, SwitchEntity, RestoreEntity):
    """Turns the watch on and off."""

    async def async_added_to_hass(self) -> None:
        """Start the watch unless it was left off before the restart."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is None or last.state != STATE_OFF:
            self.watch.start()

    async def async_will_remove_from_hass(self) -> None:
        """Stop the watch with the entity, leaving nothing behind."""
        self.watch.stop()

    @property
    def is_on(self) -> bool:
        """Whether the watch is running."""
        return self.watch.monitoring

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start watching, for an administrator or an automation."""
        await self._check_administrator()
        if not self.watch.monitoring:
            self.watch.happenings.note(MONITORING_ON)
        self.watch.start()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop watching, for an administrator or an automation."""
        await self._check_administrator()
        if self.watch.monitoring:
            self.watch.happenings.note(MONITORING_OFF)
        self.watch.stop()
        self.async_write_ha_state()
        await self.watch.async_write()

    async def _check_administrator(self) -> None:
        """Refuse a person who is not an administrator (rule CFG-02)."""
        context = self._context
        user_id = context.user_id if context is not None else None
        if user_id is None:
            return
        user = await self.hass.auth.async_get_user(user_id)
        if user is None or not user.is_admin:
            raise Unauthorized(context=context)
