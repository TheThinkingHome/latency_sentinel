# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/__init__.py, Version: 0.0.4 (2026-12-07)

"""Latency Sentinel: reports when Home Assistant or an automation is slow.

Setting up opens the database, reads today back, creates the watch and
its entities (rule STOR-08). The Monitoring switch, not setup, starts
the watch, so a switch left off stays off across a restart
(rule CFG-02). Home Assistant stopping stops the watch, and its final
write writes what is held (rules LOOP-06, STOR-05). Removing Latency
Sentinel deletes its file (rule STOR-11).
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .budget import Budget
from .const import (
    CONF_BUDGET_SECONDS,
    CONF_FULL_DETAIL,
    CONF_STORAGE_WRITE_MINUTES,
    DEFAULT_BUDGET_SECONDS,
    DEFAULT_FULL_DETAIL,
    DEFAULT_STORAGE_WRITE_MINUTES,
)
from .database import StallDatabase, remove_files
from .loop_watch import LoopWatch
from .retired import async_remove_retired

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.SWITCH]

type LatencySentinelConfigEntry = ConfigEntry[LoopWatch]


async def async_setup_entry(hass: HomeAssistant, entry: LatencySentinelConfigEntry) -> bool:
    """Open the database, read today back, then set up the entities."""
    watch = LoopWatch(hass)
    database = StallDatabase(hass)
    await database.async_open()
    watch.database = database
    watch.save_minutes = entry.options.get(CONF_STORAGE_WRITE_MINUTES, DEFAULT_STORAGE_WRITE_MINUTES)
    watch.budget = Budget(
        watch,
        entry.options.get(CONF_BUDGET_SECONDS, DEFAULT_BUDGET_SECONDS),
        entry.options.get(CONF_FULL_DETAIL, DEFAULT_FULL_DETAIL),
    )
    today = dt_util.now().date()
    watch.restore(*await database.async_load_day(today))
    watch.automations.restore(*await database.async_load_automations(today))
    watch.budget.restore_steps(await database.async_load_budget_steps(today))
    entry.runtime_data = watch

    @callback
    def _stop_with_home_assistant(event: Event) -> None:
        watch.stop()

    async def _final_write(event: Event) -> None:
        await watch.async_write()

    # Ordinary listeners, not one-time ones: unloading after Home
    # Assistant stopped would otherwise remove a listener already gone.
    entry.async_on_unload(hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, _stop_with_home_assistant))
    entry.async_on_unload(hass.bus.async_listen(EVENT_HOMEASSISTANT_FINAL_WRITE, _final_write))
    entry.async_on_unload(entry.add_update_listener(_settings_changed))
    entry.async_on_unload(async_remove_retired(hass, entry.entry_id))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _settings_changed(hass: HomeAssistant, entry: LatencySentinelConfigEntry) -> None:
    """A changed setting takes effect at once (rule CFG-05)."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: LatencySentinelConfigEntry) -> bool:
    """Stop watching, write what is held, close the file."""
    watch = entry.runtime_data
    watch.stop()
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    await watch.async_write()
    if watch.database is not None:
        await watch.database.async_close()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: LatencySentinelConfigEntry) -> None:
    """Delete the database and its folder (rule STOR-11)."""
    await hass.async_add_executor_job(remove_files, StallDatabase(hass).folder)
