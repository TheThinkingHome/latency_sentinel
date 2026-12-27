# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/events.py, Version: 0.1.4 (2026-12-27)

"""What happened in Home Assistant, kept beside the stalls so the two can
be lined up (rules EVT-01 to EVT-06).

Each one comes from something Home Assistant already announces, or from
one comparison when Latency Sentinel starts; nothing here is checked on a
timer. The only listener that hears often is the one on service calls,
and its filter looks at two strings and lets everything but a reload or
a restart go (rule EVT-05).

Integrations are kept by their domain, never by an entry's title: a title
is a person's own words and can hold a name or an address (rule EVT-06).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from awesomeversion import AwesomeVersion, AwesomeVersionException
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.const import (
    EVENT_CALL_SERVICE,
    EVENT_HOMEASSISTANT_STARTED,
    EVENT_HOMEASSISTANT_STOP,
)
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import CALLBACK_TYPE, CoreState, Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.loader import async_get_custom_components
from homeassistant.setup import async_get_setup_timings
from homeassistant.util import dt as dt_util

from .commands import KINDS as COMMAND_KINDS
from .floods import KINDS as FLOOD_KINDS
from .responses import KINDS as RESPONSE_KINDS
from .updates import KINDS as UPDATE_KINDS
from .const import DOMAIN

# The kinds kept (rule EVT-02). The words the dashboard shows for each are
# in figures.py.
STARTED = "home_assistant_started"
STOPPING = "home_assistant_stopping"
RESTART_ASKED = "restart_asked"
SLOW_SET_UP = "slow_set_up"
LOADED = "integration_loaded"
UNLOADED = "integration_unloaded"
FAILED = "integration_failed"
RELOADED = "reloaded"
UPDATED = "updated"
ROLLED_BACK = "rolled_back"
INSTALLED = "installed"
REMOVED = "removed"
MONITORING_ON = "monitoring_on"
MONITORING_OFF = "monitoring_off"
BACKUP_STARTED = "backup_started"
BACKUP_FINISHED = "backup_finished"
# The recorder fell behind writing history, or stopped (rule LOOP-14).
RECORDER_BEHIND = "recorder_behind"
RECORDER_STOPPED = "recorder_stopped"
KINDS = (
    STARTED, STOPPING, RESTART_ASKED, SLOW_SET_UP, LOADED, UNLOADED, FAILED, RELOADED, UPDATED, ROLLED_BACK,
    INSTALLED,
    REMOVED, MONITORING_ON, MONITORING_OFF, BACKUP_STARTED, BACKUP_FINISHED, RECORDER_BEHIND, RECORDER_STOPPED,
    *UPDATE_KINDS,
    *COMMAND_KINDS,
    *FLOOD_KINDS,
    *RESPONSE_KINDS,
)

# An integration whose set-up took this long or longer is kept when
# Home Assistant has started (rule EVT-03).
SLOW_SET_UP_SECONDS = 1.0

_FAILED_STATES = {
    ConfigEntryState.SETUP_ERROR,
    ConfigEntryState.SETUP_RETRY,
    ConfigEntryState.MIGRATION_ERROR,
    ConfigEntryState.FAILED_UNLOAD,
}


@dataclass(slots=True)
class Happening:
    """One thing that happened, as the file keeps it."""

    at: datetime
    kind: str
    subject: str = ""
    detail: str = ""

    @property
    def local_date(self) -> str:
        """The day it happened, in Home Assistant's own time zone."""
        return dt_util.as_local(self.at).date().isoformat()


def is_reload_or_restart(domain: str, service: str) -> bool:
    """A service call worth keeping: a reload of any kind, or Home
    Assistant asked to restart or stop (rule EVT-05). Reloading one
    entry is left out, since its unload and load are kept already."""
    if domain == "homeassistant":
        return service in ("restart", "stop", "reload_all", "reload_core_config")
    return service == "reload" or (service.startswith("reload_") and service != "reload_config_entry")


class HappeningLog:
    """Hears what happens and holds it until the next write."""

    def __init__(
        self, hass: HomeAssistant, own_entry_id: str | None = None, on_note: Callable[[], None] | None = None
    ) -> None:
        self.hass = hass
        self.own_entry_id = own_entry_id
        # Told of each happening, so an open dashboard's Refresh lights up
        # (rule DASH-10).
        self._on_note = on_note
        self.unwritten: list[Happening] = []
        self._last_state: dict[str, ConfigEntryState] = {}
        self._unsubs: list[CALLBACK_TYPE] = []

    def note(self, kind: str, subject: str = "", detail: str = "", at: datetime | None = None) -> None:
        """Keep one happening until the next write."""
        self.unwritten.append(Happening(at or dt_util.utcnow(), kind, subject, detail))
        if self._on_note is not None:
            self._on_note()

    @callback
    def start(self) -> None:
        """Listen for what Home Assistant announces (rule EVT-01)."""
        hass = self.hass
        for entry in hass.config_entries.async_entries():
            self._last_state[entry.entry_id] = entry.state
        self._unsubs.append(async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._entry_changed))
        self._unsubs.append(
            hass.bus.async_listen(EVENT_CALL_SERVICE, self._service_called, event_filter=self._worth_keeping)
        )
        self._unsubs.append(hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._stopping))
        if hass.state is not CoreState.running:
            self._unsubs.append(hass.bus.async_listen(EVENT_HOMEASSISTANT_STARTED, self._started))

    @callback
    def stop(self) -> None:
        """Stop listening: nothing is left behind (rule EVT-01)."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs = []

    # ------------------------------------------------------------ hearing

    @callback
    def _started(self, event: Event) -> None:
        """Home Assistant has started: keep it, with each integration
        that was slow to set up, slowest first (rule EVT-03)."""
        at = dt_util.utcnow()
        self.note(STARTED, at=at)
        timings = async_get_setup_timings(self.hass)
        for domain, seconds in sorted(timings.items(), key=lambda item: -item[1]):
            # Latency Sentinel's own set-up is never kept as an event.
            if seconds >= SLOW_SET_UP_SECONDS and domain != DOMAIN:
                self.note(SLOW_SET_UP, domain, f"{seconds:.1f}", at=at)

    @callback
    def _stopping(self, event: Event) -> None:
        self.note(STOPPING)

    @callback
    def _worth_keeping(self, event_data: Any) -> bool:
        return is_reload_or_restart(str(event_data.get("domain", "")), str(event_data.get("service", "")))

    @callback
    def _service_called(self, event: Event) -> None:
        domain = str(event.data.get("domain", ""))
        service = str(event.data.get("service", ""))
        if domain == "homeassistant" and service in ("restart", "stop"):
            self.note(RESTART_ASKED, "homeassistant", service)
        else:
            self.note(RELOADED, domain, service)

    @callback
    def _entry_changed(self, change: ConfigEntryChange, entry: ConfigEntry) -> None:
        """An integration loaded, unloaded or failed (rule EVT-04). While
        Home Assistant starts or stops, every integration loads or
        unloads at once, so only failures are kept then; how long each
        took to set up is kept when it has started (rule EVT-03)."""
        if change is ConfigEntryChange.REMOVED:
            self._last_state.pop(entry.entry_id, None)
            return
        state = entry.state
        # A retry passes through setting up on its way back to retrying;
        # that pass is no change, so a retrying integration is noted once,
        # and again only when it loads or fails another way (rule EVT-04).
        if state is ConfigEntryState.SETUP_IN_PROGRESS:
            return
        if self._last_state.get(entry.entry_id) is state:
            return
        self._last_state[entry.entry_id] = state
        if entry.entry_id == self.own_entry_id:
            return
        running = self.hass.state is CoreState.running
        # While Home Assistant stops, an integration still retrying is
        # cancelled, which is the stop and not a fault: nothing is kept
        # but the stop itself (rule EVT-03).
        if self.hass.state in (CoreState.stopping, CoreState.final_write, CoreState.stopped):
            return
        if state in _FAILED_STATES:
            self.note(FAILED, entry.domain, state.value)
        elif not running:
            return
        elif state is ConfigEntryState.LOADED:
            self.note(LOADED, entry.domain)
        elif state is ConfigEntryState.NOT_LOADED:
            self.note(UNLOADED, entry.domain)

    # ---------------------------------------------------------- updates

    async def async_versions_now(self) -> dict[str, str]:
        """Home Assistant's version and each custom integration's."""
        versions = {"homeassistant": HA_VERSION}
        for domain, integration in (await async_get_custom_components(self.hass)).items():
            versions[domain] = str(integration.version) if integration.version else ""
        return versions

    def compare_versions(self, before: dict[str, str] | None, now: dict[str, str]) -> None:
        """Keep each update, install and removal since the versions
        were last seen (rule EVT-02). The first start keeps none: there
        is nothing to compare with."""
        if before is None:
            return
        for domain, version in now.items():
            if domain not in before:
                self.note(INSTALLED, domain, version)
            elif before[domain] != version:
                self.note(UPDATED if _newer(version, before[domain]) else ROLLED_BACK, domain,
                          f"{before[domain]} to {version}")
        for domain, version in before.items():
            if domain not in now:
                self.note(REMOVED, domain, version)


def _newer(version: str, than: str) -> bool:
    """Whether a version is newer than another; one that cannot be read
    as a version counts as newer, as an update is the likelier change."""
    try:
        return bool(AwesomeVersion(version) > AwesomeVersion(than))
    except AwesomeVersionException:
        return True


def happenings_from_rows(rows: list[tuple[str, str, str, str]]) -> list[Happening]:
    """Happenings read back from the file."""
    return [Happening(datetime.fromisoformat(at), kind, subject, detail) for at, kind, subject, detail in rows]

