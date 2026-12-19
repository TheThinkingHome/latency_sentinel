# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/backup.py, Version: 0.0.8 (2026-12-19)

"""Hold the database's writes while Home Assistant makes a backup.

Home Assistant calls these before and after each backup, the same hooks
its own recorder uses to hold its database. A write under way finishes
before the backup starts; one that falls due during it is made when the
backup ends (rule STOR-07). Each backup's start and end are kept
beside the stalls (rule EVT-02).
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .events import BACKUP_FINISHED, BACKUP_STARTED


def _watches(hass: HomeAssistant) -> list:
    return [
        entry.runtime_data
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED and entry.runtime_data.database is not None
    ]


async def async_pre_backup(hass: HomeAssistant) -> None:
    """Hold writes for the backup."""
    for watch in _watches(hass):
        watch.happenings.note(BACKUP_STARTED)
        # No alert while the backup runs, if so chosen (rule NOTE-05).
        watch.alerts.backing_up = True
        await watch.database.async_pre_backup()


async def async_post_backup(hass: HomeAssistant) -> None:
    """Release writes, and make any that fell due meanwhile."""
    for watch in _watches(hass):
        watch.happenings.note(BACKUP_FINISHED)
        watch.alerts.backing_up = False
        if watch.database.post_backup():
            await watch.async_write()
