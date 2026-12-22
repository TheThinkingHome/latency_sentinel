# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/__init__.py, Version: 0.0.9 (2026-12-22)

"""Latency Sentinel: reports when Home Assistant or an automation is slow.

Setting up opens the database, reads today back, creates the watch and
its entities (rule STOR-08). The Monitoring switch, not setup, starts
the watch, so a switch left off stays off across a restart
(rule CFG-02). Home Assistant stopping stops the watch, and its final
write writes what is held (rules LOOP-06, STOR-05). Removing Latency
Sentinel deletes its file (rule STOR-11). The dashboard is put in the
sidebar for admins and taken out with the integration (rule DASH-01).
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Awaitable
from pathlib import Path
from typing import Any, TypeVar

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.util import dt as dt_util

from . import announcements
from .budget import Budget
from .const import (
    CONF_BUDGET_SECONDS,
    CONF_FULL_DETAIL,
    CONF_STALL_OUTLINE,
    DELTAS,
    CONF_STORAGE_WRITE_MINUTES,
    DATA_PANEL_FILE,
    DEFAULT_BUDGET_SECONDS,
    DEFAULT_FULL_DETAIL,
    DEFAULT_STALL_OUTLINE,
    DEFAULT_STORAGE_WRITE_MINUTES,
    DOMAIN,
    LOGGER,
    PANEL_ELEMENT,
    PANEL_STATIC_ROOT,
    PANEL_URL_PATH,
)
from .dashboard_api import async_register_dashboard_api
from .database import StallDatabase, remove_files
from .loop_watch import LoopWatch
from .retired import async_remove_retired

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.SWITCH]

type LatencySentinelConfigEntry = ConfigEntry[LoopWatch]

T = TypeVar("T")


class SetUpClock:
    """Times Latency Sentinel's own set-up (rule LOOP-08): how long each
    part took from start to finish, and how much of it was Latency
    Sentinel's own work on the event loop. The rest of a part's time was
    spent waiting: on a worker thread, or for the event loop while Home
    Assistant ran other work during start-up."""

    def __init__(self) -> None:
        """Start the clock."""
        self._began = time.perf_counter()
        self._part_began = self._began
        self._work_from = time.thread_time()
        self.loop_seconds = 0.0
        self.parts: dict[str, float] = {}
        self.database: dict[str, float] = {}

    async def wait(self, awaitable: Awaitable[T]) -> T:
        """Wait for something, counting the time waited as not Latency
        Sentinel's own work on the loop."""
        self.loop_seconds += time.thread_time() - self._work_from
        try:
            return await awaitable
        finally:
            self._work_from = time.thread_time()

    def part(self, name: str) -> None:
        """End a part of the set-up and note how long it took."""
        now = time.perf_counter()
        self.parts[name] = now - self._part_began
        self._part_began = now

    def done(self) -> dict[str, Any]:
        """The set-up's times, for the diagnostics download."""
        self.loop_seconds += time.thread_time() - self._work_from
        self._work_from = time.thread_time()
        return {
            "seconds": round(time.perf_counter() - self._began, 3),
            "own_work_on_event_loop_milliseconds": round(self.loop_seconds * 1e3, 3),
            "parts_seconds": {name: round(seconds, 3) for name, seconds in self.parts.items()},
            "opening_and_reading_today_back_seconds": self.database,
        }


async def async_setup_entry(hass: HomeAssistant, entry: LatencySentinelConfigEntry) -> bool:
    """Open the database, read today back, then set up the entities."""
    clock = SetUpClock()
    watch = LoopWatch(hass)
    database = StallDatabase(hass)
    await clock.wait(database.async_open())
    clock.part("opening the database")
    watch.database = database
    watch.save_minutes = entry.options.get(CONF_STORAGE_WRITE_MINUTES, DEFAULT_STORAGE_WRITE_MINUTES)
    watch.deltas = {key: entry.options[key] for key in DELTAS if key in entry.options}
    watch.budget = Budget(
        watch,
        entry.options.get(CONF_BUDGET_SECONDS, DEFAULT_BUDGET_SECONDS),
        entry.options.get(CONF_FULL_DETAIL, DEFAULT_FULL_DETAIL),
        outline=bool(entry.options.get(CONF_STALL_OUTLINE, DEFAULT_STALL_OUTLINE)),
    )
    today = dt_util.now().date()
    watch.restore(*await clock.wait(database.async_load_day(today)))
    watch.automations.restore(*await clock.wait(database.async_load_automations(today)))
    watch.budget.restore_steps(await clock.wait(database.async_load_budget_steps(today)))
    watch.updates.restore(await clock.wait(database.async_load_update_days(today)))
    watch.responses.restore(await clock.wait(database.async_load_answer_days(today)))
    watch.commands.restore(await clock.wait(database.async_load_command_days(today)))
    watch.device_states.restore(await clock.wait(database.async_load_device_states()))
    # The alerts' settings, and each device's and automation's normal
    # from yesterday (rules NOTE-04, NOTE-05).
    watch.alerts.settings = announcements.settings(dict(entry.options))
    await clock.wait(watch.async_learn_normals(write_first=False))
    # A restart or a reload starts at full detail: said, when the last
    # step had left it below (rules BUD-06, BUD-07).
    watch.budget.started_after(await clock.wait(database.async_last_budget_step()))
    clock.part("reading today back")
    # Of the reading, how long it waited for a worker thread and how long
    # the reading itself took (rule LOOP-08).
    clock.database = {
        "waiting_for_a_worker": round(database.timing[0], 3),
        "reading": round(database.timing[1], 3),
        # Of the reading, the processor time it used: the rest it waited
        # for Python's turn or the disk while Home Assistant started.
        "reading_processor": round(database.timing[2], 3),
    }
    entry.runtime_data = watch
    watch.options_set_up = dict(entry.options)
    # What happened in Home Assistant (rules EVT-01, EVT-02): listen from
    # now until unload, and keep any update since the last start.
    watch.happenings.own_entry_id = entry.entry_id
    watch.happenings.start()
    entry.async_on_unload(watch.happenings.stop)
    entry.async_on_unload(watch.stop_changes)
    versions = await clock.wait(watch.happenings.async_versions_now())
    if database.is_open:
        watch.happenings.compare_versions(await clock.wait(database.async_load_versions()), versions)
        await clock.wait(database.async_save_versions(versions))
    clock.part("reading versions")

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
    await clock.wait(hass.config_entries.async_forward_entry_setups(entry, PLATFORMS))
    clock.part("setting up its entities")
    async_register_dashboard_api(hass)
    await clock.wait(_async_register_panel(hass))
    clock.part("adding the dashboard")
    watch.set_up = clock.done()
    return True


_PANEL_SERVED = f"{DOMAIN}_panel_served"


async def _async_register_panel(hass: HomeAssistant) -> None:
    """Put the dashboard in the sidebar, for admins only (rule DASH-01).

    The file's address carries a hash of its contents: the frontend
    serves a stale copy of an address it has seen before, so a changed
    file needs a new name (rule DASH-05). A static path cannot be
    removed once registered, so each address is registered once a run
    and a reload reuses it.
    """
    module = Path(__file__).parent / "frontend" / "panel.js"
    digest = await hass.async_add_executor_job(lambda: hashlib.sha256(module.read_bytes()).hexdigest()[:12])
    url = f"{PANEL_STATIC_ROOT}/panel.{digest}.js"
    served: set[str] = hass.data.setdefault(_PANEL_SERVED, set())
    try:
        if url not in served:
            await hass.http.async_register_static_paths([StaticPathConfig(url, str(module), True)])
            served.add(url)
    except Exception as err:  # noqa: BLE001 - the dashboard never stops setup
        # A page that cannot be served is a missing page: the watch and
        # the sensors carry on.
        LOGGER.warning("Latency Sentinel could not serve its dashboard: %s", err)
        return
    hass.data[DATA_PANEL_FILE] = digest
    # panel_custom refuses a path already registered, so a panel left
    # from an earlier setup is taken down first.
    frontend.async_remove_panel(hass, PANEL_URL_PATH, warn_if_unknown=False)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_ELEMENT,
        sidebar_title="Latency Sentinel",
        sidebar_icon="mdi:timer-sand",
        module_url=url,
        embed_iframe=False,
        trust_external=False,
        require_admin=True,
    )


async def _settings_changed(hass: HomeAssistant, entry: LatencySentinelConfigEntry) -> None:
    """A changed setting takes effect at once, in the running watch, as
    Device Sentinel does: nothing is set up again, so the dashboard is
    never taken down under the person using it (rule CFG-05). The
    announcements are read where they are used (rule NOTE-01)."""
    watch = entry.runtime_data
    options = dict(entry.options)
    watch.alerts.settings = announcements.settings(options)
    if not announcements.only_announcements_changed(watch.options_set_up, options):
        watch.change_settings(
            options.get(CONF_STORAGE_WRITE_MINUTES, DEFAULT_STORAGE_WRITE_MINUTES),
            options.get(CONF_BUDGET_SECONDS, DEFAULT_BUDGET_SECONDS),
            options.get(CONF_FULL_DETAIL, DEFAULT_FULL_DETAIL),
            bool(options.get(CONF_STALL_OUTLINE, DEFAULT_STALL_OUTLINE)),
            {key: options[key] for key in DELTAS if key in options},
        )
    watch.options_set_up = options


async def async_unload_entry(hass: HomeAssistant, entry: LatencySentinelConfigEntry) -> bool:
    """Stop watching, write what is held, close the file."""
    watch = entry.runtime_data
    watch.stop()
    frontend.async_remove_panel(hass, PANEL_URL_PATH, warn_if_unknown=False)
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    await watch.async_write()
    if watch.database is not None:
        await watch.database.async_close()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: LatencySentinelConfigEntry) -> None:
    """Delete the database and its folder (rule STOR-11)."""
    await hass.async_add_executor_job(remove_files, StallDatabase(hass).folder)
