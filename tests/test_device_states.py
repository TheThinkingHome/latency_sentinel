# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_device_states.py, Version: 0.0.7 (2026-12-15)

"""What Device Sentinel says of each device (rule LOOP-20), stalls during
a backup (rule DASH-21), the step that sent a command (rule LOOP-19) and
Command Line's own timer timed as updates (rule LOOP-15)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.latency_sentinel import device_states, events, figures
from custom_components.latency_sentinel.commands import KeptCommand
from custom_components.latency_sentinel.device_states import DeviceStates
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics
from custom_components.latency_sentinel.events import Happening

from .test_commands import _send, _settle
from .test_commands import device as device  # noqa: F401 - the fixture, shared


def _states() -> tuple[DeviceStates, list]:
    told: list = []
    return DeviceStates(None, lambda *args: told.append(args)), told  # type: ignore[arg-type]


# -------------------------------------------------- Device Sentinel's states

def test_a_fault_marks_a_stopped_device_and_a_recovery_clears_it() -> None:
    """A device that stopped reporting is marked from Device Sentinel's
    fault; a problem that leaves it reporting is shown but not kept with a
    command; a recovery clears its kind (rule LOOP-20)."""
    states, _ = _states()
    states._read(device_states.EVENT_FAULT, {"device_id": "d1", "name": "Hall", "kinds": ["frozen", "low_battery"],
                                             "since": "2026-12-15T19:05:00+00:00"})
    states._read(device_states.EVENT_FAULT, {"device_id": "d2", "kinds": ["low_battery"]})
    assert states.state_of("d1") == "frozen"
    assert states.state_of("d2") == ""
    assert states.now_of("d1") == {"words": "stopped reporting", "since": "2026-12-15T19:05:00+00:00", "stopped": "1"}
    assert states.now_of("d2")["words"] == "low battery" and not states.now_of("d2")["stopped"]
    states._read(device_states.EVENT_RECOVERED, {"device_id": "d1", "kind": "frozen"})
    assert states.state_of("d1") == "" and states.now_of("d1")["words"] == "low battery"
    states._read(device_states.EVENT_RECOVERED, {"device_id": "d1", "kind": "low_battery"})
    assert states.now_of("d1") is None


def test_a_problem_set_aside_clears_it() -> None:
    """A problem withdrawn (set aside, muted, removed, or its wait grown)
    ends with no recovery; without hearing it a mark would stay for ever."""
    states, _ = _states()
    states._read(device_states.EVENT_FAULT, {"device_id": "d1", "kinds": ["unavailable"]})
    states._read(device_states.EVENT_WITHDRAWN, {"device_id": "d1", "kinds": ["unavailable"], "reason": "set_aside"})
    assert states.now_of("d1") is None


def test_an_outage_marks_only_the_devices_it_names() -> None:
    """An outage marks the devices it names; one that names none marks no
    device (rule LOOP-20). Each outage and its end is told for the
    Stalls list."""
    states, told = _states()
    states._read(device_states.EVENT_UPSTREAM_DOWN, {"kind": "bridge", "name": "Zigbee2MQTT bridge", "devices": 2,
                                                     "since": "2026-12-15T19:00:00+00:00", "device_ids": ["d1", "d2"]})
    states._read(device_states.EVENT_UPSTREAM_DOWN, {"kind": "broker", "name": "MQTT broker", "devices": 40})
    assert states.state_of("d1") == "upstream:Zigbee2MQTT bridge"
    assert states.state_of("d9") == ""
    assert states.as_dict()["outages"] == 2 and states.as_dict()["outages_naming_devices"] == 1
    states._read(device_states.EVENT_UPSTREAM_RESTORED, {"kind": "bridge", "name": "Zigbee2MQTT bridge", "devices": 2,
                                                         "for_seconds": 95, "device_ids": ["d1", "d2"]})
    assert states.state_of("d1") == ""
    assert [t[0] for t in told] == [device_states.UPSTREAM_DOWN, device_states.UPSTREAM_DOWN, device_states.UPSTREAM_RESTORED]
    assert figures._upstream_words(*told[0]) == "Zigbee2MQTT bridge down, 2 devices (Device Sentinel)"
    assert figures._upstream_words(*told[2]) == "Zigbee2MQTT bridge back after 1 min 35 s, 2 devices (Device Sentinel)"
    assert device_states.stopped_words("upstream:Zigbee2MQTT bridge") == "while Zigbee2MQTT bridge was down"
    assert device_states.stopped_words("frozen") == "the device was stopped reporting"


def test_what_device_sentinel_said_survives_a_restart() -> None:
    states, _ = _states()
    states._read(device_states.EVENT_FAULT, {"device_id": "d1", "kinds": ["frozen"]})
    again, _ = _states()
    again.restore(states.dumps())
    again.restore("not json")
    assert again.state_of("d1") == "frozen"


async def test_heard_live_and_kept_with_a_command(hass: HomeAssistant, loaded_entry, device) -> None:  # noqa: F811
    """Live: Device Sentinel's fault is heard on the bus, a command sent
    to the device meanwhile keeps it, the Devices view says it beside the
    device and on the command, and it survives the file (rules LOOP-19,
    LOOP-20)."""
    watch = loaded_entry.runtime_data
    hass.bus.async_fire(device_states.EVENT_FAULT, {"device_id": "device-1", "name": "Porch", "kinds": ["frozen"],
                                                   "since": dt_util.utcnow().isoformat()})
    await hass.async_block_till_done()
    device.wait = 0.0
    await _send(hass, device)
    await _settle(hass)
    (kept,) = watch.commands.unwritten
    assert kept.device_state == "frozen"
    await watch.async_write()
    built = await watch.async_with_period_commands(
        dt_util.utcnow() - timedelta(hours=1), dt_util.utcnow(), lambda c, a: figures._pairs(c, a, "device-1")
    )
    assert figures._answer_row(built[0])["device_state"] == "the device was stopped reporting"
    devices = await figures.async_devices(hass, watch)
    (row,) = [r for r in devices["devices"] if r["device_id"] == "device-1"]
    assert row["device_sentinel_now"]["words"] == "stopped reporting"
    saved = await watch.database.async_load_device_states()
    assert "device-1" in saved
    diagnostics = await async_get_config_entry_diagnostics(hass, loaded_entry)
    assert diagnostics["device_sentinel_states"]["stopped_reporting"] == 1


# -------------------------------------------------- during a backup

def _happening(kind: str, at: datetime) -> Happening:
    return Happening(at, kind, "", "")


def test_a_stall_during_a_backup_is_marked() -> None:
    """A stall that overlaps one of Home Assistant's own backups is
    marked, and each cause counts how many of its stalls did (rule
    DASH-21); a backup not yet finished runs to now."""
    from custom_components.latency_sentinel.database import StoredStall  # noqa: PLC0415

    start = datetime(2026, 12, 15, 14, 0, tzinfo=dt_util.UTC)
    windows = figures.backup_windows([
        _happening(events.BACKUP_STARTED, start), _happening(events.BACKUP_FINISHED, start + timedelta(seconds=100)),
        _happening(events.BACKUP_STARTED, start + timedelta(hours=1)),
    ], now=(start + timedelta(hours=1, seconds=30)).timestamp())
    assert len(windows) == 2 and windows[1][1] - windows[1][0] == 30

    def stall(at: datetime, seconds: float) -> StoredStall:
        return StoredStall(at.date().isoformat(), at.isoformat(), seconds, False, "watchdog", "command_line", None,
                           ["a.py:1 in f"], 1)

    stalls = [stall(start + timedelta(seconds=20), 2.0), stall(start + timedelta(seconds=101), 2.0),
              stall(start + timedelta(minutes=30), 1.0), stall(start + timedelta(hours=1, seconds=10), 1.0)]
    built = figures._build_rows(stalls, [], {"command_line": "Command line"}, windows)
    assert [row[12] for row in reversed(built["rows"])] == [1, 1, 0, 1]
    (cause,) = built["by_cause"]
    assert (cause["stalls"], cause["during_backups"]) == (4, 3)


# -------------------------------------------------- the step that sent it

def test_a_run_gives_its_commands_the_step_that_sent_them(hass: HomeAssistant) -> None:
    from custom_components.latency_sentinel.commands import CommandWatch  # noqa: PLC0415

    watch = CommandWatch(hass, lambda *a: None, lambda since: [], lambda *a: None, lambda e: False)
    now = dt_util.utcnow()

    def kept(seconds: float, who: str) -> KeptCommand:
        at = now + timedelta(seconds=seconds)
        return KeptCommand("2026-12-15", at.isoformat(), "light.hall", "d1", "zha", "light.turn_on", who,
                           40, 5, 20, 0, "", False)

    watch.unwritten = [kept(0.1, "automation.hall"), kept(1.5, "automation.hall"), kept(0.2, "person")]
    run = SimpleNamespace(entity_id="automation.hall", working_steps=[
        (now, now + timedelta(seconds=1), "action/0 light.turn_on"),
        (now + timedelta(seconds=1), now + timedelta(seconds=2), "Lights: action/1 light.turn_on"),
    ])
    watch.name_steps(run)
    assert [c.step for c in watch.unwritten] == ["action/0 light.turn_on", "Lights: action/1 light.turn_on", ""]


async def test_a_held_command_names_the_step_that_sent_it(hass: HomeAssistant, loaded_entry) -> None:
    """The Stalls list says the step of the run that sent a held command,
    read from the command kept, unwritten or in the file (rule LOOP-19)."""
    watch = loaded_entry.runtime_data
    now = dt_util.utcnow()
    sent = now - timedelta(milliseconds=900)
    watch.commands.unwritten.append(KeptCommand(
        "2026-12-15", sent.isoformat(), "light.hall", "d1", "zha", "light.turn_on", "automation.hall",
        900, 5, 20, 700, "hue", False, "action/2 light.turn_on",
    ))
    detail = "light.hall|d1|automation.hall|900|5|20|700|hue|875|0|0|||"
    held = Happening(now, "command_held", "zha", detail)
    steps = await figures._held_steps(watch, [held])
    assert steps == {id(held): "action/2 light.turn_on"}
    await watch.async_write()
    assert await figures._held_steps(watch, [held]) == {id(held): "action/2 light.turn_on"}
    words = figures._command_words("ZHA", detail, {}, steps[id(held)])
    assert words.startswith("Command to light.hall from automation.hall at action/2 light.turn_on took")


# -------------------------------------------------- Command Line's own timer

async def test_command_line_runs_are_counted_as_updates(hass: HomeAssistant, loaded_entry) -> None:
    """Command Line runs each entity's command on its own timer; each run
    is counted with the integration's updates, with its own interval
    (rule LOOP-15)."""
    from homeassistant.setup import async_setup_component  # noqa: PLC0415

    watch = loaded_entry.runtime_data
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "command_line", {"command_line": [
        {"sensor": {"name": "Garage temperature", "command": "echo 21", "scan_interval": 3600}},
    ]})
    await hass.async_block_till_done()
    await asyncio.sleep(0.2)
    assert watch.updates.own_timers >= 1
    before = watch.updates.today.get("command_line")
    counted = before.updates if before else 0
    await hass.services.async_call(
        "homeassistant", "update_entity", {"entity_id": "sensor.garage_temperature"}, blocking=True
    )
    await hass.async_block_till_done()
    assert watch.updates.today["command_line"].updates == counted + 1


async def test_command_line_loaded_later_is_timed_too(hass: HomeAssistant, loaded_entry) -> None:
    from homeassistant.setup import async_setup_component  # noqa: PLC0415

    watch = loaded_entry.runtime_data
    watch.updates.uninstall()
    watch._time_updates()
    assert watch.updates.own_timers == 0
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "command_line", {"command_line": [
        {"sensor": {"name": "Shed", "command": "echo 1", "scan_interval": 3600}},
    ]})
    await hass.async_block_till_done()
    assert watch.updates.own_timers >= 1



async def test_a_command_line_run_longer_than_its_interval_is_listed(hass: HomeAssistant, loaded_entry) -> None:
    """A Command Line run that takes longer than its own interval is told
    once, as any slow update is (rule LOOP-15)."""
    from homeassistant.setup import async_setup_component  # noqa: PLC0415

    from custom_components.latency_sentinel import updates  # noqa: PLC0415

    watch = loaded_entry.runtime_data
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "command_line", {"command_line": [
        {"sensor": {"name": "Slow one", "command": "sleep 1.3; echo 1", "scan_interval": 1, "command_timeout": 5}},
    ]})
    await hass.async_block_till_done()
    await hass.services.async_call("homeassistant", "update_entity", {"entity_id": "sensor.slow_one"}, blocking=True)
    await hass.async_block_till_done()
    told = [h for h in watch.happenings.unwritten if h.kind == updates.SLOW and h.subject == "command_line"]
    assert told and told[0].detail.startswith("sensor.slow_one|")
    assert told[0].detail.split("|")[2] == "1000"
