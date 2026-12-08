# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_events.py, Version: 0.0.5 (2026-12-08)

"""What happened in Home Assistant, kept beside the stalls (rules EVT-01
to EVT-06)."""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange, ConfigEntryState
from homeassistant.const import EVENT_CALL_SERVICE, EVENT_HOMEASSISTANT_STARTED, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.latency_sentinel import backup, events
from custom_components.latency_sentinel.const import DOMAIN
from custom_components.latency_sentinel.database import FILE, FOLDER, Batch
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics
from custom_components.latency_sentinel.events import Happening, HappeningLog, is_reload_or_restart

NAME = "Latency Sentinel"


def _kinds(watch) -> list[tuple[str, str, str]]:
    return [(h.kind, h.subject, h.detail) for h in watch.happenings.unwritten]


def _rows(hass: HomeAssistant, query: str) -> list[tuple]:
    with sqlite3.connect(Path(hass.config.path(FOLDER)) / FILE) as connection:
        return connection.execute(query).fetchall()


async def _set_up(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


# ----------------------------------------------------------- integrations

async def test_an_integration_loading_and_unloading_is_kept(hass: HomeAssistant, loaded_entry) -> None:
    other = MockConfigEntry(domain="hue", title="Living room bridge")
    other.add_to_hass(hass)
    other.mock_state(hass, ConfigEntryState.LOADED)
    other.mock_state(hass, ConfigEntryState.NOT_LOADED)
    assert _kinds(loaded_entry.runtime_data) == [(events.LOADED, "hue", ""), (events.UNLOADED, "hue", "")]


async def test_a_change_that_leaves_the_state_alone_is_not_kept(hass: HomeAssistant, loaded_entry) -> None:
    other = MockConfigEntry(domain="hue", title="Bridge")
    other.add_to_hass(hass)
    other.mock_state(hass, ConfigEntryState.LOADED)
    # A title or options change is announced with the state unchanged.
    async_dispatcher_send(hass, SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryChange.UPDATED, other)
    assert _kinds(loaded_entry.runtime_data) == [(events.LOADED, "hue", "")]
    other.mock_state(hass, ConfigEntryState.NOT_LOADED)


async def test_a_failure_is_kept_with_its_state(hass: HomeAssistant, loaded_entry) -> None:
    other = MockConfigEntry(domain="frigate", title="Frigate")
    other.add_to_hass(hass)
    other.mock_state(hass, ConfigEntryState.SETUP_RETRY)
    assert _kinds(loaded_entry.runtime_data) == [(events.FAILED, "frigate", "setup_retry")]


async def test_a_retrying_integration_is_kept_once(hass: HomeAssistant, loaded_entry) -> None:
    """Each retry passes through setting up and back (rule EVT-04)."""
    other = MockConfigEntry(domain="androidtv", title="TV")
    other.add_to_hass(hass)
    for _ in range(4):
        other.mock_state(hass, ConfigEntryState.SETUP_IN_PROGRESS)
        other.mock_state(hass, ConfigEntryState.SETUP_RETRY)
    other.mock_state(hass, ConfigEntryState.SETUP_IN_PROGRESS)
    other.mock_state(hass, ConfigEntryState.LOADED)
    assert _kinds(loaded_entry.runtime_data) == [
        (events.FAILED, "androidtv", "setup_retry"),
        (events.LOADED, "androidtv", ""),
    ]
    other.mock_state(hass, ConfigEntryState.NOT_LOADED)


async def test_while_starting_only_failures_are_kept(hass: HomeAssistant, loaded_entry) -> None:
    """Every integration loads while Home Assistant starts; their set-up
    times are kept when it has started instead (rule EVT-03)."""
    hass.set_state(CoreState.starting)
    loads = MockConfigEntry(domain="hue", title="Bridge")
    fails = MockConfigEntry(domain="frigate", title="Frigate")
    for entry in (loads, fails):
        entry.add_to_hass(hass)
    loads.mock_state(hass, ConfigEntryState.LOADED)
    fails.mock_state(hass, ConfigEntryState.SETUP_ERROR)
    hass.set_state(CoreState.running)
    assert _kinds(loaded_entry.runtime_data) == [(events.FAILED, "frigate", "setup_error")]
    loads.mock_state(hass, ConfigEntryState.NOT_LOADED)


async def test_while_stopping_nothing_but_the_stop_is_kept(hass: HomeAssistant, loaded_entry) -> None:
    """A retrying integration is cancelled as Home Assistant stops; that
    is the stop, not a fault (rule EVT-03)."""
    other = MockConfigEntry(domain="androidtv", title="TV")
    other.add_to_hass(hass)
    other.mock_state(hass, ConfigEntryState.SETUP_RETRY)
    loaded_entry.runtime_data.happenings.unwritten.clear()
    hass.set_state(CoreState.stopping)
    other.mock_state(hass, ConfigEntryState.SETUP_ERROR)
    other.mock_state(hass, ConfigEntryState.NOT_LOADED)
    hass.set_state(CoreState.running)
    assert _kinds(loaded_entry.runtime_data) == []


async def test_its_own_entry_is_left_out(hass: HomeAssistant, loaded_entry) -> None:
    await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert all(h.subject != DOMAIN for h in loaded_entry.runtime_data.happenings.unwritten)


# --------------------------------------------------------- start and stop

async def test_started_is_kept_with_the_slow_set_ups(hass: HomeAssistant) -> None:
    hass.set_state(CoreState.starting)
    entry = await _set_up(hass)
    with patch.object(events, "async_get_setup_timings", return_value={"light": 0.2, "hue": 3.24, "zha": 12.0, DOMAIN: 2.5}):
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await hass.async_block_till_done()
    hass.set_state(CoreState.running)
    assert _kinds(entry.runtime_data)[-3:] == [
        (events.STARTED, "", ""),
        (events.SLOW_SET_UP, "zha", "12.0"),
        (events.SLOW_SET_UP, "hue", "3.2"),
    ]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_stopping_is_kept_and_written(hass: HomeAssistant) -> None:
    entry = await _set_up(hass)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    await entry.runtime_data.async_write()
    assert ("home_assistant_stopping",) in _rows(hass, "SELECT kind FROM events")
    await hass.config_entries.async_unload(entry.entry_id)


# ---------------------------------------------------------------- services

def test_only_reloads_and_restarts_are_worth_keeping() -> None:
    assert is_reload_or_restart("automation", "reload")
    assert is_reload_or_restart("template", "reload")
    assert is_reload_or_restart("homeassistant", "restart")
    assert is_reload_or_restart("homeassistant", "reload_core_config")
    assert is_reload_or_restart("mqtt", "reload_something")
    assert not is_reload_or_restart("homeassistant", "reload_config_entry")
    assert not is_reload_or_restart("light", "turn_on")
    assert not is_reload_or_restart("homeassistant", "update_entity")


async def test_a_reload_and_a_restart_are_kept(hass: HomeAssistant, loaded_entry) -> None:
    for domain, service in (("light", "turn_on"), ("automation", "reload"), ("homeassistant", "restart")):
        hass.bus.async_fire(EVENT_CALL_SERVICE, {"domain": domain, "service": service})
    await hass.async_block_till_done()
    assert _kinds(loaded_entry.runtime_data) == [
        (events.RELOADED, "automation", "reload"),
        (events.RESTART_ASKED, "homeassistant", "restart"),
    ]


async def test_nothing_is_heard_after_unload(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await hass.config_entries.async_unload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    watch.happenings.unwritten.clear()
    hass.bus.async_fire(EVENT_CALL_SERVICE, {"domain": "automation", "service": "reload"})
    await hass.async_block_till_done()
    assert watch.happenings.unwritten == []


# ---------------------------------------------------------------- updates

def test_versions_compared(hass: HomeAssistant) -> None:
    log = HappeningLog(hass)
    log.compare_versions(None, {"homeassistant": "2026.12.0"})
    assert log.unwritten == []
    log.compare_versions(
        {"homeassistant": "2026.11.3", "frigate": "5.4.0", "zha_probe": "7.0.0", "old_one": "1.0"},
        {"homeassistant": "2026.12.0", "frigate": "5.4.0", "zha_probe": "6.9.1", "llmvision": "1.5.2"},
    )
    assert [(h.kind, h.subject, h.detail) for h in log.unwritten] == [
        (events.UPDATED, "homeassistant", "2026.11.3 to 2026.12.0"),
        (events.ROLLED_BACK, "zha_probe", "7.0.0 to 6.9.1"),
        (events.INSTALLED, "llmvision", "1.5.2"),
        (events.REMOVED, "old_one", "1.0"),
    ]


async def test_an_update_is_found_at_start(hass: HomeAssistant) -> None:
    entry = await _set_up(hass)
    assert not [h for h in entry.runtime_data.happenings.unwritten if h.kind == events.UPDATED]
    with sqlite3.connect(Path(hass.config.path(FOLDER)) / FILE) as connection:
        connection.execute("UPDATE meta SET value = '{\"homeassistant\": \"2026.1.0\"}' WHERE key = 'versions'")
    connection.close()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    updated = [h for h in entry.runtime_data.happenings.unwritten if h.kind == events.UPDATED]
    assert [h.subject for h in updated] == ["homeassistant"]
    assert updated[0].detail.startswith("2026.1.0 to ")
    await hass.config_entries.async_unload(entry.entry_id)


# ------------------------------------------------- monitoring and backups

async def test_monitoring_switched_is_kept(hass: HomeAssistant, loaded_entry) -> None:
    for service in ("turn_off", "turn_on"):
        await hass.services.async_call(
            "switch", service, {"entity_id": "switch.latency_sentinel_monitoring"}, blocking=True
        )
    kinds = [h.kind for h in loaded_entry.runtime_data.happenings.unwritten]
    assert events.MONITORING_ON in kinds
    # Switching off writes at once, so it is in the file.
    assert (events.MONITORING_OFF,) in _rows(hass, "SELECT kind FROM events")


async def test_a_backup_is_kept(hass: HomeAssistant, loaded_entry) -> None:
    await backup.async_pre_backup(hass)
    await backup.async_post_backup(hass)
    await loaded_entry.runtime_data.async_write()
    assert {(events.BACKUP_STARTED,), (events.BACKUP_FINISHED,)} <= set(_rows(hass, "SELECT kind FROM events"))


# ------------------------------------------------------------------ storage

async def test_kept_across_a_restart(hass: HomeAssistant, loaded_entry) -> None:
    loaded_entry.runtime_data.happenings.note(events.RELOADED, "automation", "reload")
    await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    record = await loaded_entry.runtime_data.async_today_record()
    assert (events.RELOADED, "automation") in [(h.kind, h.subject) for h in record.happenings]


async def test_kept_for_14_days(hass: HomeAssistant, loaded_entry) -> None:
    now = dt_util.utcnow()
    database = loaded_entry.runtime_data.database
    await database.async_write(
        Batch(happenings=[Happening(now - timedelta(days=days), events.RELOADED, f"d{days}") for days in (13, 15)])
    )
    assert [row[0] for row in _rows(hass, "SELECT subject FROM events WHERE subject LIKE 'd%'")] == ["d13"]


async def test_no_entry_title_reaches_the_file_or_the_diagnostics(hass: HomeAssistant, loaded_entry) -> None:
    """A title is a person's own words (rule EVT-06)."""
    other = MockConfigEntry(domain="hue", title="Jamie's house 192.168.1.20")
    other.add_to_hass(hass)
    other.mock_state(hass, ConfigEntryState.LOADED)
    await loaded_entry.runtime_data.async_write()
    assert "Jamie" not in str(_rows(hass, "SELECT * FROM events"))
    data = await async_get_config_entry_diagnostics(hass, loaded_entry)
    assert data["events_today"][-1]["subject"] == "hue"
    assert "Jamie" not in str(data)
    other.mock_state(hass, ConfigEntryState.NOT_LOADED)


# ------------------------------------------------------------ told in words

def _told(happenings: list) -> list[str]:
    from custom_components.latency_sentinel.figures import _events_in_words

    return [event["words"] for event in _events_in_words(happenings, {"wyoming": "Wyoming Protocol", "zha": "Zigbee Home Automation"})]


def test_one_integration_doing_the_same_at_once_is_one_line() -> None:
    """Four entries of one integration failing in the same moment are
    told once, with how many (rule EVT-04)."""
    from datetime import datetime, timedelta, timezone

    from custom_components.latency_sentinel.events import FAILED, Happening

    at = datetime(2026, 12, 8, 14, 1, 21, tzinfo=timezone.utc)
    happenings = [Happening(at + timedelta(milliseconds=i), FAILED, "wyoming", "setup_retry") for i in range(4)]
    happenings.append(Happening(at + timedelta(minutes=5), FAILED, "wyoming", "setup_retry"))
    happenings.append(Happening(at + timedelta(milliseconds=2), FAILED, "zha", "setup_retry"))
    # The same failure five minutes later is a repeat, told once already.
    assert _told(happenings) == [
        "Wyoming Protocol failed to load, retrying (4)",
        "Zigbee Home Automation failed to load, retrying",
    ]


def test_a_start_never_names_latency_sentinel() -> None:
    """Latency Sentinel's own set-up is left out of the start's line, even
    where an earlier build kept it (rule EVT-03)."""
    from datetime import datetime, timezone

    from custom_components.latency_sentinel.events import SLOW_SET_UP, STARTED, Happening

    at = datetime(2026, 12, 8, 17, 12, 49, tzinfo=timezone.utc)
    told = _told([Happening(at, STARTED), Happening(at, SLOW_SET_UP, DOMAIN, "2.5"), Happening(at, SLOW_SET_UP, "zha", "7.3")])
    assert told == ["Home Assistant started. Slowest to set up: Zigbee Home Automation 7.3 s"]


def test_a_failure_repeated_is_told_once_until_it_loads() -> None:
    """An integration that keeps failing the same way is told once, until
    it loads or Home Assistant starts again; several entries failing in
    one moment stay one line with a count (rule EVT-04)."""
    from datetime import datetime, timedelta, timezone

    from custom_components.latency_sentinel.events import FAILED, LOADED, STARTED, Happening

    at = datetime(2026, 12, 8, 13, 0, tzinfo=timezone.utc)
    happenings = [
        Happening(at, FAILED, "zha", "setup_retry"),
        Happening(at + timedelta(minutes=10), FAILED, "zha", "setup_retry"),
        Happening(at + timedelta(minutes=20), FAILED, "zha", "setup_retry"),
        Happening(at + timedelta(minutes=30), LOADED, "zha"),
        Happening(at + timedelta(minutes=40), FAILED, "zha", "setup_retry"),
        Happening(at + timedelta(minutes=50), STARTED),
        Happening(at + timedelta(minutes=51), FAILED, "zha", "setup_retry"),
        *(Happening(at + timedelta(minutes=55, milliseconds=i), FAILED, "wyoming", "setup_retry") for i in range(4)),
        *(Happening(at + timedelta(minutes=65, milliseconds=i), FAILED, "wyoming", "setup_retry") for i in range(4)),
    ]
    told = list(reversed(_told(happenings)))
    assert told == [
        "Zigbee Home Automation failed to load, retrying",
        "Zigbee Home Automation loaded",
        "Zigbee Home Automation failed to load, retrying",
        "Home Assistant started",
        "Zigbee Home Automation failed to load, retrying",
        "Wyoming Protocol failed to load, retrying (4)",
    ]
