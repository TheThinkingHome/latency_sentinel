# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_device_states.py, Version: 1.5.2 (2026-12-30)

"""What Device Sentinel says of each device (rule LOOP-20), stalls during
a backup (rule DASH-21), the step that sent a command (rule LOOP-19) and
Command Line's own timer timed as updates (rule LOOP-15)."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.latency_sentinel import commands as commands_module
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


@pytest.mark.parametrize("first", device_states.STOPPED_KINDS)
@pytest.mark.parametrize("last", device_states.STOPPED_KINDS)
def test_the_end_of_a_silence_ends_it_whatever_it_was_called(first: str, last: str) -> None:
    """Device Sentinel says nothing when a silent device goes from frozen
    to unavailable, or back, so it recovers under another name than the
    one announced. Its other problems stay until their own end (rule
    LOOP-20)."""
    for ended in (
        (device_states.EVENT_RECOVERED, {"device_id": "d1", "kind": last}),
        (device_states.EVENT_WITHDRAWN, {"device_id": "d1", "kinds": [last], "reason": "muted"}),
    ):
        states, _ = _states()
        states._read(device_states.EVENT_FAULT, {"device_id": "d1", "kinds": [first, "low_battery"]})
        assert states.state_of("d1") == first
        states._read(*ended)
        assert states.state_of("d1") == "" and states.now_of("d1")["words"] == "low battery"
        states._read(device_states.EVENT_RECOVERED, {"device_id": "d1", "kind": "low_battery"})
        assert states.now_of("d1") is None


def test_the_end_of_another_problem_leaves_a_silence() -> None:
    states, _ = _states()
    states._read(device_states.EVENT_FAULT, {"device_id": "d1", "kinds": ["frozen", "low_battery"]})
    states._read(device_states.EVENT_RECOVERED, {"device_id": "d1", "kind": "low_battery"})
    assert states.state_of("d1") == "frozen"


def test_an_answer_ends_a_silence_that_began_before_it() -> None:
    """A device that confirms a command reports. A stop that began after
    the answer stays, as does a low battery (rule LOOP-20)."""
    began = datetime(2026, 12, 15, 19, 5, tzinfo=dt_util.UTC)
    for since in (began.isoformat(), "2026-12-15T14:05:00-05:00", "", "not a time"):
        states, _ = _states()
        states._read(device_states.EVENT_FAULT, {"device_id": "d1", "kinds": ["frozen", "low_battery"], "since": since})
        states.answered("d2", began)
        assert states.state_of("d1") == "frozen"
        if since in (began.isoformat(), "2026-12-15T14:05:00-05:00"):
            states.answered("d1", began - timedelta(seconds=1))
            assert states.state_of("d1") == "frozen"
        states.answered("d1", dt_util.utcnow() + timedelta(seconds=5))
        assert states.state_of("d1") == "" and states.now_of("d1")["words"] == "low battery"


async def test_a_mark_left_by_an_older_version_ends_with_the_next_answer(
    hass: HomeAssistant, loaded_entry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Heard live: a mark already stuck in the file ends when the device
    confirms a command, and not when it gives no answer (rule LOOP-20)."""
    from custom_components.latency_sentinel import responses  # noqa: PLC0415

    monkeypatch.setattr(responses, "SETTLED_SECONDS", 0.01)
    watch = loaded_entry.runtime_data
    watch.device_states.restore(json.dumps({"faults": {"device-1": {
        "kinds": ["frozen"], "since": "2026-12-03T03:17:21-05:00", "name": "Porch"}}}))
    now = dt_util.utcnow()

    async def heard(**changed) -> None:
        hass.bus.async_fire(responses.EVENT_RESPONSE, {
            "device_id": "device-1", "entity_id": "light.porch", "context_id": "c1", "integration": "zha",
            "service": "light.turn_on", "sent": now.isoformat(), **changed})
        await asyncio.sleep(0.1)
        await hass.async_block_till_done()

    await heard(outcome="no_response", gave_up=(now + timedelta(seconds=60)).isoformat())
    assert watch.device_states.state_of("device-1") == "frozen"
    await heard(outcome="confirmed", reported=(now + timedelta(seconds=0.2)).isoformat())
    assert watch.device_states.state_of("device-1") == ""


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


def test_the_last_announcements_heard_are_kept_newest_first() -> None:
    """Each announcement heard is kept, newest first, the last 20, with
    when, which, the registry id and the kinds; names and anything not a
    plain word stay out (rule LOOP-20)."""
    states, _ = _states()
    states._read(device_states.EVENT_FAULT, {"device_id": "d1", "name": "Porch light", "kinds": ["frozen", "Porch"]})
    states._read(device_states.EVENT_RECOVERED, {"device_id": "d1", "name": "Porch light", "kind": "frozen"})
    states._read(device_states.EVENT_WITHDRAWN, {"device_id": "d2", "name": "Fridge", "kinds": ["unavailable"],
                                                 "reason": "hub_down"})
    states._read(device_states.EVENT_UPSTREAM_DOWN, {"kind": "zigbee2mqtt", "name": "Upstairs network",
                                                     "devices": 12, "device_ids": ["d3"]})
    states._read(device_states.EVENT_UPSTREAM_RESTORED, {"kind": "Upstairs network", "devices": 12})
    heard = states.as_dict()["last_heard"]
    for line in heard:
        assert line.pop("at_utc")
    assert heard == [
        {"event": "upstream_restored", "kind": "", "devices": 12, "names_devices": False},
        {"event": "upstream_down", "kind": "zigbee2mqtt", "devices": 12, "names_devices": True},
        {"event": "withdrawn", "device_id": "d2", "kinds": ["unavailable"], "reason": "hub_down"},
        {"event": "recovered", "device_id": "d1", "kind": "frozen"},
        {"event": "fault", "device_id": "d1", "kinds": ["frozen"]},
    ]
    said = json.dumps(states.as_dict()["last_heard"]) + json.dumps(json.loads(states.dumps())["last_heard"])
    assert not any(name in said for name in ("Porch", "Fridge", "Upstairs"))
    for number in range(25):
        states._read(device_states.EVENT_FAULT, {"device_id": f"d{number}", "kinds": ["frozen"]})
    heard = states.as_dict()["last_heard"]
    assert len(heard) == device_states.LAST_HEARD == 20
    assert heard[0]["device_id"] == "d24"


def test_the_last_announcements_heard_survive_a_restart() -> None:
    """Kept in the file, and those heard after the restart come after them
    (rule LOOP-20)."""
    states, _ = _states()
    states._read(device_states.EVENT_FAULT, {"device_id": "before", "kinds": ["frozen"]})
    again, _ = _states()
    again._read(device_states.EVENT_RECOVERED, {"device_id": "after", "kind": "frozen"})
    again.restore(states.dumps())
    assert [line["device_id"] for line in again.as_dict()["last_heard"]] == ["after", "before"]


async def test_the_last_announcements_heard_are_in_the_diagnostics(hass: HomeAssistant, loaded_entry) -> None:
    hass.bus.async_fire(device_states.EVENT_FAULT, {"device_id": "device1", "name": "Porch", "kinds": ["frozen"]})
    await hass.async_block_till_done()
    diagnostics = await async_get_config_entry_diagnostics(hass, loaded_entry)
    (line,) = diagnostics["device_sentinel_states"]["last_heard"]
    assert (line["event"], line["device_id"], line["kinds"]) == ("fault", "device1", ["frozen"])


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


def test_the_step_is_the_one_whose_action_sent_it(hass: HomeAssistant) -> None:
    """Home Assistant announces a command a moment before its trace stamps
    the step, so the condition before it also holds the moment. The light
    gets its own step, not the condition, and the timer started next gets
    its own, not the light's; a command from a step that names no action
    gets the latest step to start (rule LOOP-19). The times are a Master
    Closet run on a tester's house."""
    from custom_components.latency_sentinel.commands import CommandWatch  # noqa: PLC0415

    watch = CommandWatch(hass, lambda *a: None, lambda since: [], lambda *a: None, lambda e: False)
    at = datetime(2026, 12, 16, 11, 53, 25, 520000, tzinfo=dt_util.UTC)

    def ms(value: float) -> datetime:
        return at + timedelta(milliseconds=value)

    def kept(sent: datetime, entity: str, service: str) -> KeptCommand:
        return KeptCommand("2026-12-16", sent.isoformat(), entity, "", "mqtt", service,
                           "automation.light_control_master_closet", 1, 0, 1, 0, "", False)

    watch.unwritten = [
        kept(ms(4.990), "switch.master_closet_lights", "switch.turn_on"),
        kept(ms(10.781), "timer.master_closet_occupancy_timer", "timer.start"),
        kept(ms(20.100), "light.closet_strip", "light.turn_on"),
    ]
    run = SimpleNamespace(entity_id="automation.light_control_master_closet", working_steps=[
        (ms(4.8), ms(5.1), "action/0/choose/0/conditions/0 step"),
        (ms(5.1), ms(10.9), "action/0/choose/0/sequence/1 switch.turn_on"),
        (ms(10.9), ms(18.0), "action/0/choose/0/sequence/2 timer.start"),
        (ms(18.0), ms(20.0), "action/0/choose/0/sequence/3 step"),
        (ms(20.2), ms(25.0), "action/0/choose/0/sequence/4 step"),
    ])
    watch.name_steps(run)
    assert [c.step for c in watch.unwritten] == [
        "action/0/choose/0/sequence/1 switch.turn_on",
        "action/0/choose/0/sequence/2 timer.start",
        "action/0/choose/0/sequence/4 step",
    ]


def test_a_command_through_homeassistant_gets_its_step(hass: HomeAssistant) -> None:
    """homeassistant.turn_off reaches a switch as switch.turn_off; its step
    is still the one that asked."""
    from custom_components.latency_sentinel import commands as commands_module  # noqa: PLC0415

    at = datetime(2026, 12, 16, 12, 0, tzinfo=dt_util.UTC)
    steps = [
        (at, at + timedelta(milliseconds=3), "action/3/choose/1/sequence/3 input_boolean.turn_on"),
        (at + timedelta(milliseconds=3), at + timedelta(milliseconds=40), "action/3/choose/1/sequence/4 homeassistant.turn_off"),
    ]
    assert commands_module._step_that_sent(steps, at + timedelta(milliseconds=2.9), "switch.turn_off") == (
        "action/3/choose/1/sequence/4 homeassistant.turn_off")
    assert commands_module._step_that_sent(steps, at + timedelta(seconds=5), "switch.turn_off") == ""


@pytest.mark.parametrize("read_after", [0.05, 2.5], ids=["run read first", "commands kept first"])
async def test_a_real_run_gives_each_command_its_own_step(hass: HomeAssistant, loaded_entry, nothing_written, monkeypatch, read_after) -> None:
    """A real automation shaped like a tester's Master Closet one: a choose
    whose condition is checked just before its actions. Each command gets
    the step that sent it, one sent through homeassistant.turn_off and one
    inside a called script too, whether the run is read before its
    commands are kept or after (rule LOOP-19)."""
    from homeassistant.setup import async_setup_component  # noqa: PLC0415

    from custom_components.latency_sentinel import automations  # noqa: PLC0415

    monkeypatch.setattr(automations, "READ_AFTER_SECONDS", read_after)
    monkeypatch.setattr(automations, "SETTLED_SECONDS", 0.3)
    watch = loaded_entry.runtime_data
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {
        "closet_light": {}, "closet_fan": {"initial": True}, "closet_strip": {}}})
    assert await async_setup_component(hass, "timer", {"timer": {"closet": {"duration": 60}}})
    assert await async_setup_component(hass, "script", {"script": {"closet_extra": {"sequence": [
        {"action": "input_boolean.toggle", "target": {"entity_id": "input_boolean.closet_strip"}}]}}})
    assert await async_setup_component(hass, "automation", {"automation": [{
        "id": "closet", "alias": "Closet", "triggers": [{"trigger": "event", "event_type": "ls_test"}],
        "actions": [{"choose": [{
            "conditions": [{"condition": "template", "value_template": "{{ true }}"}],
            "sequence": [
                {"action": "input_boolean.turn_on", "target": {"entity_id": "input_boolean.closet_light"}},
                {"action": "timer.start", "target": {"entity_id": "timer.closet"}},
                {"action": "homeassistant.turn_off", "target": {"entity_id": "input_boolean.closet_fan"}},
                {"action": "script.closet_extra"},
            ]}]}],
    }]})
    await hass.async_block_till_done()
    hass.bus.async_fire("ls_test")
    await hass.async_block_till_done()
    await asyncio.sleep(read_after + 1.5)
    await _settle(hass)
    await asyncio.sleep(0.5)
    await hass.async_block_till_done()
    steps = {c.entity_id: (c.who, c.step) for c in watch.commands.unwritten}
    assert steps == {
        "input_boolean.closet_light": ("automation.closet", "action/0/choose/0/sequence/0 input_boolean.turn_on"),
        "timer.closet": ("automation.closet", "action/0/choose/0/sequence/1 timer.start"),
        "input_boolean.closet_fan": ("automation.closet", "action/0/choose/0/sequence/2 homeassistant.turn_off"),
        "input_boolean.closet_strip": ("script.closet_extra", "sequence/0 input_boolean.toggle"),
    }
    await hass.services.async_call("timer", "cancel", {"entity_id": "timer.closet"}, blocking=True)
    await hass.async_block_till_done()


async def test_a_held_command_names_the_step_that_sent_it(hass: HomeAssistant, loaded_entry) -> None:
    """The Stalls list says the step of the run that sent a held command,
    read from the command kept, unwritten or in the file (rule LOOP-19)."""
    watch = loaded_entry.runtime_data
    now = dt_util.utcnow()
    sent = now - timedelta(milliseconds=900)
    # Dated the day it was sent: a write takes out what is over 14 days old.
    watch.commands.unwritten.append(KeptCommand(
        dt_util.as_local(sent).date().isoformat(), sent.isoformat(), "light.hall", "d1", "zha", "light.turn_on",
        "automation.hall",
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

async def _command_line_then_latency_sentinel(hass: HomeAssistant, name: str, scan_interval: int):
    """As on a house: Command Line's sensor is set up, and its timer
    started, before Latency Sentinel is."""
    from homeassistant.setup import async_setup_component  # noqa: PLC0415
    from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: PLC0415

    from custom_components.latency_sentinel.const import DOMAIN, NAME  # noqa: PLC0415

    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "command_line", {"command_line": [
        {"sensor": {"name": name, "command": "echo 21", "scan_interval": scan_interval}},
    ]})
    await hass.async_block_till_done()
    entry = MockConfigEntry(domain=DOMAIN, title=NAME)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _command_line_timer_runs(hass: HomeAssistant, seconds: int) -> None:
    """Let Command Line's own timer run its command once."""
    from pytest_homeassistant_custom_component.common import async_fire_time_changed  # noqa: PLC0415

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds + 1))
    await hass.async_block_till_done()
    await asyncio.sleep(0.3)
    await hass.async_block_till_done()


async def test_command_lines_own_timer_is_counted(hass: HomeAssistant, quick_checks) -> None:
    """Command Line runs each sensor's command on a timer of its own, which
    holds the method it was given when the sensor was added. On a house the
    sensor is added before Latency Sentinel starts, so each run is timed
    where Command Line looks it up afresh; a run its timer starts is
    counted with Command Line's updates (rule LOOP-15)."""
    entry = await _command_line_then_latency_sentinel(hass, "Garage temperature", 30)
    watch = entry.runtime_data
    assert watch.updates.own_timers == 4
    before = watch.updates.today.get("command_line")
    counted = before.updates if before else 0
    await _command_line_timer_runs(hass, 30)
    assert watch.updates.today["command_line"].updates == counted + 1
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_command_line_loaded_after_latency_sentinel_is_counted_too(hass: HomeAssistant, loaded_entry) -> None:
    """Command Line loaded once Latency Sentinel is running is timed as
    soon as it loads (rule LOOP-15)."""
    from homeassistant.setup import async_setup_component  # noqa: PLC0415

    watch = loaded_entry.runtime_data
    watch.updates.uninstall()
    watch._time_updates()
    assert watch.updates.own_timers == 0
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "command_line", {"command_line": [
        {"sensor": {"name": "Shed", "command": "echo 1", "scan_interval": 30}},
    ]})
    await hass.async_block_till_done()
    assert watch.updates.own_timers == 4
    before = watch.updates.today.get("command_line")
    counted = before.updates if before else 0
    await _command_line_timer_runs(hass, 30)
    assert watch.updates.today["command_line"].updates == counted + 1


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


# -------------------------------------------------- a command with no step

def _watch_with_gap(hass: HomeAssistant):
    from custom_components.latency_sentinel.commands import CommandWatch  # noqa: PLC0415

    watch = CommandWatch(hass, lambda *a: None, lambda since: [], lambda *a: None, lambda e: False)
    at = dt_util.utcnow()

    def kept(seconds: float, who: str, entity: str = "light.hall") -> KeptCommand:
        return KeptCommand("2026-12-17", (at + timedelta(seconds=seconds)).isoformat(), entity, "d1", "zha",
                           "light.turn_on", who, 40, 5, 20, 0, "", False)

    run = SimpleNamespace(entity_id="automation.hall", working_steps=[
        (at, at + timedelta(seconds=1), "action/0 light.turn_on"),
        (at + timedelta(seconds=2), at + timedelta(seconds=3), "action/1 delay"),
    ])
    return watch, kept, run


async def test_a_command_with_no_step_waits_for_its_run_and_writes_no_file(hass: HomeAssistant, freezer) -> None:
    """A command a run sent that goes into the file with no step waits for
    its run, until the run was read and named none, or it has waited the
    most; nothing is written to Latency Sentinel's folder for it (rule
    LOOP-19)."""
    watch, kept, run = _watch_with_gap(hass)
    watch.unwritten = [kept(0.1, "automation.hall"), kept(1.5, "automation.hall"), kept(1.5, "person"),
                       kept(30, "script.porch", "light.porch")]
    watch.name_steps(run)
    watch.written(len(watch.unwritten))
    assert watch.unwritten == []
    assert [c.who for c in watch.awaiting] == ["script.porch"]
    freezer.tick(commands_module.STEP_WAIT_AT_MOST + timedelta(minutes=1))
    watch.written(0)
    assert watch.awaiting == []
    await hass.async_block_till_done()
    time.sleep(0.2)
    assert list(Path(hass.config.path("latency_sentinel")).glob("missing_step_*")) == []


def test_at_most_so_many_commands_wait_for_their_runs(hass: HomeAssistant) -> None:
    watch, kept, _run = _watch_with_gap(hass)
    many = commands_module.AWAITING_AT_MOST + 5
    watch.unwritten = [kept(n / 1000, "automation.hall") for n in range(many)]
    watch.written(many)
    assert len(watch.awaiting) == commands_module.AWAITING_AT_MOST
    assert watch.awaiting[0].sent_utc == kept(5 / 1000, "automation.hall").sent_utc


# -------------------------------------------------- the step found later

def _parcel_box(hass: HomeAssistant):
    """A tester's parcel box case: the cover's
    open, sent at :19.730 by one script and 15.1 s long, finished 10 ms
    after the guard log's notify that another script sent at :34.815, so
    it was kept after it."""
    from custom_components.latency_sentinel.commands import CommandWatch  # noqa: PLC0415

    watch = CommandWatch(hass, lambda *a: None, lambda since: [], lambda *a: None, lambda e: False)

    def at(text: str) -> datetime:
        return datetime.fromisoformat(f"2026-12-17T21:28:{text}+00:00")

    def kept(sent: str, entity: str, service: str, who: str, total_ms: int) -> KeptCommand:
        return KeptCommand("2026-12-17", at(sent).isoformat(), entity, "", "", service, who,
                           total_ms, 0, 0, 0, "", False)

    record = "script.parcel_box_record"
    actuate = "script.parcel_box_open_and_check"
    commands = [
        kept("34.812000", "input_text.gate_status", "input_text.set_value", actuate, 1),
        kept("34.815079", "notify.guard_log", "notify.send_message", record, 9),
        kept("34.826000", "input_text.guard_last", "input_text.set_value", record, 0),
        kept("19.730000", "cover.gate", "cover.open_cover", actuate, 15104),
    ]
    run = SimpleNamespace(entity_id=record, working_steps=[
        (at("34.814211"), at("34.814427"), "sequence/0 step"),
        (at("34.814427"), at("34.814625"), "sequence/1 logbook.log"),
        (at("34.814625"), at("34.814846"), "sequence/2 system_log.write"),
        (at("34.814846"), at("34.825997"), "sequence/3 notify.send_message"),
        (at("34.825997"), at("34.827462"), "sequence/4 input_text.set_value"),
    ])
    return watch, commands, run


def test_a_slow_command_kept_later_does_not_stop_the_naming(hass: HomeAssistant) -> None:
    """Commands are kept as each finishes, so a slow one sent before the
    run can sit after the run's own: the run's commands still get their
    steps, and the slow one is left for its own run (rule LOOP-19)."""
    watch, commands, run = _parcel_box(hass)
    watch.unwritten = list(commands)
    watch.name_steps(run)
    assert [c.step for c in watch.unwritten] == [
        "", "sequence/3 notify.send_message", "sequence/4 input_text.set_value", "",
    ]


def test_a_run_read_after_its_commands_were_written_names_them_then(hass: HomeAssistant, freezer) -> None:
    """Written before the run was read: the step is found when it is, and
    kept for the next write to fill in, and no file is told."""
    freezer.move_to("2026-12-17T21:28:40+00:00")
    watch, commands, run = _parcel_box(hass)
    watch.unwritten = list(commands)
    watch.written(len(commands))
    assert len(watch.awaiting) == 4
    watch.name_steps(run)
    assert [(step, sent[17:26], entity) for step, _day, sent, entity in watch.step_updates] == [
        ("sequence/3 notify.send_message", "34.815079", "notify.guard_log"),
        ("sequence/4 input_text.set_value", "34.826000", "input_text.guard_last"),
    ]
    assert [c.entity_id for c in watch.awaiting] == ["input_text.gate_status", "cover.gate"]


async def test_a_step_found_later_is_filled_in_the_file(hass: HomeAssistant, loaded_entry, freezer) -> None:
    """The next write fills in the step of a command already written, and
    only where none was kept (rule LOOP-19)."""
    import sqlite3  # noqa: PLC0415

    freezer.move_to("2026-12-17T21:28:40+00:00")
    watch = loaded_entry.runtime_data
    _, commands, run = _parcel_box(hass)
    watch.commands.unwritten = list(commands)
    await watch.async_write()
    assert watch.commands.unwritten == [] and len(watch.commands.awaiting) == 4
    watch.commands.name_steps(run)
    await watch.async_write()
    assert watch.commands.step_updates == []

    def read() -> list[tuple[str, str]]:
        with sqlite3.connect(watch.database.path) as connection:
            return connection.execute("SELECT entity_id, step FROM commands ORDER BY sent_utc").fetchall()

    assert await hass.async_add_executor_job(read) == [
        ("cover.gate", ""),
        ("input_text.gate_status", ""),
        ("notify.guard_log", "sequence/3 notify.send_message"),
        ("input_text.guard_last", "sequence/4 input_text.set_value"),
    ]


# -------------------------------------------------- an entity that runs its own actions

def test_a_command_to_a_template_entity_is_not_credited_to_the_run_it_starts(hass: HomeAssistant) -> None:
    """A template cover runs its own action in the command's context, so
    the script that starts a moment later is the command's doing, not its
    sender; for other entities a run starting within the leeway can still
    be the sender (rule LOOP-19)."""
    from custom_components.latency_sentinel.commands import CommandWatch  # noqa: PLC0415

    asked: list[float] = []

    def started_by(_context: str, _sent: datetime, leeway: float) -> str | None:
        asked.append(leeway)
        return "script.parcel_box_manager" if leeway > 0 else None

    watch = CommandWatch(hass, lambda *a: None, lambda since: [], started_by, lambda e: False)
    context = SimpleNamespace(id="c1", user_id="u1")
    sent = dt_util.utcnow()
    assert watch._who(context, sent, "template") == "person"
    assert watch._who(context, sent, "zha") == "script.parcel_box_manager"
    assert asked == [0.0, commands_module.SENT_LEEWAY]


def test_a_called_script_that_started_after_the_command_gives_it_no_step(hass: HomeAssistant) -> None:
    """A tester's parcel box case: the manager set two texts 0.5 ms apart
    and then called the loop script, whose first step, also setting a
    text, began 1.9 ms after the first. Each command keeps the manager's
    own step that sent it."""
    def at(text: str) -> datetime:
        return datetime.fromisoformat(f"2026-12-17T21:28:{text}+00:00")

    steps = [
        (at("19.731500"), at("19.732030"), "sequence/2 step"),
        (at("19.732030"), at("19.732560"), "sequence/3 input_text.set_value"),
        (at("19.732560"), at("19.733700"), "sequence/4 input_text.set_value"),
        (at("19.733900"), at("19.734100"), "Parcel Box Loop: sequence/0 input_text.set_value"),
    ]
    # The manager's two texts, 0.5 ms apart: each keeps its own step.
    assert commands_module._step_that_sent(steps, at("19.732039"), "input_text.set_value") == (
        "sequence/3 input_text.set_value"
    )
    assert commands_module._step_that_sent(steps, at("19.732571"), "input_text.set_value") == (
        "sequence/4 input_text.set_value"
    )
    # The run's own steps keep their leeway: one stamped 3 ms after its
    # command still sent it; the called script's, 0.05 ms after, did not.
    assert commands_module._step_that_sent(steps, at("19.729030"), "input_text.set_value") == (
        "sequence/3 input_text.set_value"
    )
    assert commands_module._step_that_sent(steps, at("19.733850"), "input_text.set_value") == (
        "sequence/4 input_text.set_value"
    )


def test_each_alike_command_takes_the_step_that_had_started(hass: HomeAssistant) -> None:
    """A tester's trace: the manager's two text steps began 0.32 ms apart,
    each a moment before its own command. The first command, nearer the
    second step's start than its own, keeps its own step."""
    def at(text: str) -> datetime:
        return datetime.fromisoformat(f"2026-12-19T12:30:{text}+00:00")

    steps = [
        (at("52.744041"), at("52.744199"), "sequence/2 step"),
        (at("52.744199"), at("52.744522"), "sequence/3 input_text.set_value"),
        (at("52.744522"), at("52.745009"), "sequence/4 input_text.set_value"),
        (at("52.745009"), at("52.745330"), "sequence/5 step"),
    ]
    assert commands_module._step_that_sent(steps, at("52.744382"), "input_text.set_value") == (
        "sequence/3 input_text.set_value"
    )
    assert commands_module._step_that_sent(steps, at("52.744724"), "input_text.set_value") == (
        "sequence/4 input_text.set_value"
    )
    # Stamped after its command, as on the developer's house: the first
    # alike step after the moment, within the leeway.
    assert commands_module._step_that_sent(steps, at("52.744100"), "input_text.set_value") == (
        "sequence/3 input_text.set_value"
    )
