# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_commands.py, Version: 0.1.4 (2026-12-27)

"""Commands Home Assistant held: each command timed in three parts, its
turn, Home Assistant's own code and the wait outside; listed only when
Home Assistant held it; never in the way of a command (rule LOOP-16)."""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import logging
import pathlib
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.const import HASSIO_USER_NAME
from homeassistant.core import Context, HomeAssistant, ServiceCall, ServiceRegistry, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceNotFound
from homeassistant.helpers import service as service_helper
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.latency_sentinel import commands, floods
from custom_components.latency_sentinel.automations import TRACE_DATA, _Waiting
from custom_components.latency_sentinel.cause import Cause
from custom_components.latency_sentinel.figures import _command_words, _event_words, sending_integration

SLOW_ONE = pathlib.Path(__file__).parent / "fixtures" / "custom_components" / "slow_one" / "__init__.py"
ORIGINAL = Entity.__dict__["async_request_call"]
ORIGINAL_CALL = ServiceRegistry.__dict__["async_call"]
HUE = Cause("hue", "aiohue", ("hue/light.py:10 update",), 3)
ZHA = Cause("zha", "zigpy", ("zha/light.py:10 turn_on",), 3)


def _burn(seconds: float) -> None:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass


class _Device(Entity):
    """A device's entity: its command runs Home Assistant's code for so
    long, waits outside so long, then fails or not."""

    _attr_should_poll = False

    def __init__(self, hass: HomeAssistant, entity_id: str = "light.porch") -> None:
        self.hass = hass
        self.entity_id = entity_id
        self.platform = SimpleNamespace(platform_name="zha")
        self.device_entry = SimpleNamespace(id="device-1")
        self.work = 0.0
        self.wait = 0.0
        self.fail = False
        self.on_worked = None

    async def async_turn_on(self, **kwargs) -> None:
        _burn(self.work)
        if self.on_worked is not None:
            self.on_worked()
        await asyncio.sleep(self.wait)
        if self.fail:
            raise HomeAssistantError("the device refused")


@pytest.fixture
def device(hass: HomeAssistant) -> _Device:
    """One entity, reached by the action test.turn_on as any entity is."""
    entity = _Device(hass)
    entities = {entity.entity_id: entity}

    async def turn_on(call: ServiceCall) -> None:
        await service_helper.entity_service_call(hass, entities, "async_turn_on", call)

    hass.services.async_register("test", "turn_on", turn_on)
    return entity


async def _send(hass: HomeAssistant, entity: Entity, context: Context | None = None) -> None:
    await hass.services.async_call("test", "turn_on", {"entity_id": entity.entity_id}, blocking=True, context=context)


async def _settle(hass: HomeAssistant) -> None:
    """Past the second a command waits to be judged."""
    await asyncio.sleep(commands.SETTLED_SECONDS + 0.3)
    await hass.async_block_till_done()


def _told(loaded_entry) -> list[tuple[str, list[str]]]:
    return [
        (h.subject, h.detail.split("|")[:11])
        for h in loaded_entry.runtime_data.happenings.unwritten
        if h.kind == commands.HELD
    ]


async def test_commands_are_timed_while_monitoring_and_given_back_after(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    assert watch.commands.installed
    assert Entity.__dict__["async_request_call"] is not ORIGINAL
    watch.stop()
    assert Entity.__dict__["async_request_call"] is ORIGINAL
    watch.start()
    await hass.config_entries.async_unload(loaded_entry.entry_id)
    assert Entity.__dict__["async_request_call"] is ORIGINAL


async def test_home_assistants_own_code_is_what_holds_it(hass: HomeAssistant, loaded_entry, device, hass_admin_user) -> None:
    device.work = 0.6
    device.wait = 0.3
    # The watchdog sees the command's own code as a stall in ZHA; the
    # same moment kept twice is counted once.
    device.on_worked = lambda: [loaded_entry.runtime_data.record_stall(0.6, ZHA) for _ in range(2)]
    await _send(hass, device, Context(user_id=hass_admin_user.id))
    await _settle(hass)
    told = _told(loaded_entry)
    assert len(told) == 1, told
    integration, (entity, device_id, who, total, turn, running, held, stall, waiting, update, failed) = told[0]
    assert (integration, entity, device_id, who) == ("zha", "light.porch", "device-1", commands.PERSON)
    assert 600 <= int(running) < 900, told
    assert int(turn) < 100 and 300 <= int(waiting) < 450
    # A stall inside its own running time is its own, not one that held it.
    assert int(held) < 100, told
    assert (update, failed) == ("0", "0")
    assert abs(int(total) - int(turn) - int(running) - int(waiting)) <= 2


async def test_the_sender_of_a_long_command_that_writes_its_state_is_kept(
    hass: HomeAssistant, loaded_entry, device
) -> None:
    """A live test: a voice satellite's announcement waited 12.8 s and the
    satellite wrote its state as it spoke; Home Assistant clears the
    entity's record of the call once it is over 5 s old, so the sender was
    lost when read at the end (rule LOOP-16)."""
    watch = loaded_entry.runtime_data
    context = Context()
    watch.automations._waiting["speak"] = _Waiting(
        "automation", "speak", None, context.id, "automation.speak_events", "Speak events",
        dt_util.utcnow() - timedelta(seconds=1), 0.0,
    )
    device.work = 0.6
    device.wait = 0.4

    def spoke() -> None:
        # While it waits, the state written over 5 s after the call: what
        # Home Assistant then does to the record (Entity._async_write_ha_state).
        device._context = device._context_set = None

    device.on_worked = lambda: hass.loop.call_later(0.2, spoke)
    await _send(hass, device, context)
    await _settle(hass)
    assert device._context is None
    told = _told(loaded_entry)
    assert len(told) == 1 and told[0][1][2] == "automation.speak_events", told


async def test_a_long_wait_outside_is_counted_not_listed(hass: HomeAssistant, loaded_entry, device) -> None:
    device.wait = 0.7
    await _send(hass, device)
    await _settle(hass)
    assert _told(loaded_entry) == []
    day = loaded_entry.runtime_data.commands.today["zha"]
    assert (day.commands, day.held) == (1, 0)
    assert day.longest_seconds >= 0.7


async def test_a_stall_overlapping_the_wait_is_told_as_at_most(hass: HomeAssistant, loaded_entry, device) -> None:
    watch = loaded_entry.runtime_data
    device.wait = 0.8

    async def stall_while_it_waits() -> None:
        await asyncio.sleep(0.7)
        watch.record_stall(0.6, HUE)

    side = hass.async_create_task(stall_while_it_waits())
    await _send(hass, device)
    await side
    await _settle(hass)
    told = _told(loaded_entry)
    assert len(told) == 1, told
    _, (_, _, _, _, _, running, held, stall, waiting, _, _) = told[0]
    assert stall == "hue"
    assert 550 <= int(held) <= 650, told
    assert int(held) <= int(waiting)
    assert int(running) < 100


async def test_a_stall_after_the_answer_held_nothing(hass: HomeAssistant, loaded_entry, device) -> None:
    device.wait = 0.6
    await _send(hass, device)
    await asyncio.sleep(0.5)
    loaded_entry.runtime_data.record_stall(0.4, HUE)
    await _settle(hass)
    assert _told(loaded_entry) == []


async def test_the_wait_for_its_turn_is_home_assistants(hass: HomeAssistant, loaded_entry, device) -> None:
    device.parallel_updates = asyncio.Semaphore(1)
    device.wait = 0.6
    await asyncio.gather(_send(hass, device), _send(hass, device))
    await _settle(hass)
    told = _told(loaded_entry)
    assert len(told) == 1, told
    _, (_, _, _, total, turn, _, _, _, waiting, _, _) = told[0]
    assert 550 <= int(turn) < 900, told
    assert int(waiting) >= 550
    assert loaded_entry.runtime_data.commands.today["zha"].commands == 2


async def test_a_command_sent_while_its_update_runs_says_so(hass: HomeAssistant, loaded_entry, device) -> None:
    async def slow_fetch() -> int:
        await asyncio.sleep(1.0)
        return 1

    coordinator = DataUpdateCoordinator(
        hass, logging.getLogger("test"), config_entry=None, name="Test fetcher",
        update_method=slow_fetch, update_interval=timedelta(seconds=60),
    )
    device.coordinator = coordinator
    device.work = 0.6
    refresh = hass.async_create_task(coordinator.async_refresh())
    await asyncio.sleep(0.1)
    await _send(hass, device)
    await refresh
    await coordinator.async_shutdown()
    await _settle(hass)
    told = _told(loaded_entry)
    assert len(told) == 1 and told[0][1][9] == "1", told


async def test_who_sent_it_is_the_run_with_its_context(hass: HomeAssistant, loaded_entry, device) -> None:
    watch = loaded_entry.runtime_data
    context = Context()
    watch.automations._waiting["porch"] = _Waiting(
        "automation", "porch", None, context.id, "automation.porch_lights", "Porch lights", dt_util.utcnow(), 0.0
    )
    device.work = 0.6
    await _send(hass, device, context)
    await _settle(hass)
    assert _told(loaded_entry)[0][1][2] == "automation.porch_lights"


async def test_a_command_from_an_automation_with_no_id_names_it(hass: HomeAssistant, loaded_entry, device) -> None:
    """An automation with no id keeps no trace, but Home Assistant still
    announces its start with the context its commands carry: the command
    names it, with the step kept as "no id". A run of another context is
    not taken for it (rule LOOP-19)."""
    watch = loaded_entry.runtime_data
    context = Context()
    hass.bus.async_fire("automation_triggered", {"name": "Gate Clock", "entity_id": "automation.gate_clock"}, context=context)
    hass.bus.async_fire("automation_triggered", {"name": "Other", "entity_id": "automation.other"}, context=Context())
    await hass.async_block_till_done()
    device.work = 0.6
    await _send(hass, device, context)
    await _send(hass, device, Context())
    await _settle(hass)
    kept = {command.who: command for command in watch.commands.unwritten}
    assert kept["automation.gate_clock"].step == commands.STEP_NO_ID
    assert "automation.other" not in kept
    assert watch.automations.has_no_id("automation.gate_clock")
    # Nothing waits for a trace that will never come.
    assert not watch.commands.awaiting


async def test_a_script_an_automation_called_is_who_sent_it(hass: HomeAssistant, loaded_entry, device) -> None:
    watch = loaded_entry.runtime_data
    context = Context()
    now = dt_util.utcnow()
    watch.automations._waiting["porch"] = _Waiting(
        "automation", "porch", None, context.id, "automation.porch_lights", "Porch lights",
        now - timedelta(seconds=2), 0.0,
    )
    watch.automations._waiting["lights_on"] = _Waiting(
        "script", "lights_on", None, context.id, "script.lights_on", "Lights on", now - timedelta(seconds=1), 0.0
    )
    device.work = 0.6
    await _send(hass, device, context)
    await _settle(hass)
    assert _told(loaded_entry)[0][1][2] == "script.lights_on"


async def test_a_script_started_while_a_command_waits_did_not_send_it(
    hass: HomeAssistant, loaded_entry, device
) -> None:
    """A live test: the automation's script sent the
    command, and a second script it started a second later shares the
    context but cannot have sent it."""
    watch = loaded_entry.runtime_data
    context = Context()
    watch.automations._waiting["test"] = _Waiting(
        "script", "test", None, context.id, "script.held_command", "Held command",
        dt_util.utcnow() - timedelta(seconds=2), 0.0,
    )

    async def started_meanwhile() -> None:
        await asyncio.sleep(0.4)
        watch.automations._waiting["hold"] = _Waiting(
            "script", "hold", None, context.id, "script.hold_home_assistant", "Hold", dt_util.utcnow(), 0.0
        )

    device.wait = 0.8
    side = hass.async_create_task(started_meanwhile())
    task = hass.async_create_task(_send(hass, device, context))

    async def stall_late() -> None:
        await asyncio.sleep(0.7)
        watch.record_stall(0.6, HUE)

    await asyncio.gather(task, side, stall_late())
    await _settle(hass)
    told = _told(loaded_entry)
    assert len(told) == 1 and told[0][1][2] == "script.held_command", told


async def test_a_script_that_finished_before_the_command_did_not_send_it(
    hass: HomeAssistant, loaded_entry, device
) -> None:
    """A live test: a script the sender called and waited for started
    later than the sender and shares its context, but had finished
    before the command was sent."""
    watch = loaded_entry.runtime_data
    context = Context()
    now = dt_util.utcnow()
    watch.automations._waiting["run"] = _Waiting(
        "script", "run", "1", context.id, "script.stalls_run", "Stalls run", now - timedelta(seconds=8), 0.0
    )
    watch.automations._waiting["hold"] = _Waiting(
        "script", "hold", "2", context.id, "script.hold_home_assistant", "Hold", now - timedelta(seconds=7), 0.0
    )
    finished = SimpleNamespace(
        context=context,
        as_short_dict=lambda: {"state": "stopped", "timestamp": {"finish": now - timedelta(seconds=5)}},
    )
    running = SimpleNamespace(context=context, as_short_dict=lambda: {"state": "running", "timestamp": {}})
    hass.data[TRACE_DATA] = {"hold": {"2": finished}, "run": {"1": running}}
    device.work = 0.6
    await _send(hass, device, context)
    await _settle(hass)
    told = _told(loaded_entry)
    assert len(told) == 1 and told[0][1][2] == "script.stalls_run", told


@pytest.mark.parametrize("integration", ["automation", "script"])
async def test_commands_to_automations_and_scripts_are_left_out(
    hass: HomeAssistant, loaded_entry, device, integration
) -> None:
    device.platform = SimpleNamespace(platform_name=integration)
    device.work = 0.6
    await _send(hass, device)
    await _settle(hass)
    assert _told(loaded_entry) == []
    assert integration not in loaded_entry.runtime_data.commands.today
    assert loaded_entry.runtime_data.commands.unwritten == []


async def test_a_failing_command_still_fails_and_is_told(hass: HomeAssistant, loaded_entry, device) -> None:
    device.work = 0.6
    device.fail = True
    with pytest.raises(HomeAssistantError, match="the device refused"):
        await _send(hass, device)
    await _settle(hass)
    assert _told(loaded_entry)[0][1][10] == "1"


async def test_a_cancelled_command_is_cancelled(hass: HomeAssistant, loaded_entry, device) -> None:
    device.wait = 5.0
    task = hass.async_create_task(_send(hass, device))
    await asyncio.sleep(0.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_a_fault_in_the_stopwatch_never_stops_a_command(hass: HomeAssistant, loaded_entry, device, monkeypatch) -> None:
    def broken(*args, **kwargs) -> None:
        raise RuntimeError("bookkeeping fault")

    monkeypatch.setattr(loaded_entry.runtime_data.commands, "_command_ended", broken)
    monkeypatch.setattr(loaded_entry.runtime_data.commands, "_updating", broken)
    device.wait = 0.01
    await _send(hass, device)


async def test_a_place_not_as_expected_is_left_alone_and_said_once(
    hass: HomeAssistant, loaded_entry, monkeypatch, caplog
) -> None:
    watch = loaded_entry.runtime_data
    watch.stop()
    monkeypatch.setattr(commands, "PLACE", ("homeassistant.helpers.entity", "Entity", "no_such_place"))
    watch.start()
    watch.stop()
    watch.start()
    assert Entity.__dict__["async_request_call"] is ORIGINAL
    assert not watch.commands.installed
    assert caplog.text.count("could not time Entity.no_such_place") == 1


async def test_past_the_days_lines_a_held_command_is_counted_not_listed(hass: HomeAssistant, loaded_entry, device) -> None:
    watch = loaded_entry.runtime_data
    watch.commands.lines_today = commands.LINES_PER_DAY
    device.work = 0.6
    await _send(hass, device)
    await _settle(hass)
    assert _told(loaded_entry) == []
    assert watch.commands.today["zha"].held == 1
    watch.commands.new_day()
    assert watch.commands.today == {} and watch.commands.lines_today == 0


async def test_the_diagnostics_carry_todays_commands(hass: HomeAssistant, loaded_entry, device) -> None:
    from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics

    device.wait = 0.01
    await _send(hass, device)
    diagnostics = await async_get_config_entry_diagnostics(hass, loaded_entry)
    assert diagnostics["commands_today"]["timing_commands"] is True
    assert diagnostics["commands_today"]["integrations"]["zha"]["commands"] == 1


def test_commands_are_told_in_plain_words() -> None:
    names = {"hue": "Philips Hue"}
    assert _command_words("ZHA", "light.porch|d|automation.porch_lights|2300|0|100|400|hue|2200|0|0", names) == (
        "Command to light.porch from automation.porch_lights took 2.30 s: 0.10 s in Home Assistant, "
        "2.20 s waiting for ZHA, up to 0.40 s of it held by Philips Hue"
    )
    assert _command_words("ZHA", "light.porch|d|person|1300|600|100|0||600|1|1") == (
        "Command to light.porch from a person failed after 1.30 s: 0.70 s in Home Assistant "
        "(0.60 s waiting its turn), 0.60 s waiting for ZHA, sent while its update was running"
    )
    assert _command_words("TP-Link", "switch.kettle|||800|0|700|0||100|0|0") == (
        "Command to switch.kettle took 0.80 s: 0.70 s in Home Assistant, 0.10 s waiting for TP-Link"
    )
    assert _command_words("Template", "switch.porch_light|||1618|0|1618|0||0|0|0") == (
        "Command to switch.porch_light took 1.62 s: 1.62 s in Home Assistant"
    )
    assert _event_words(commands.HELD, "ZHA", "x") == "A command to ZHA held"


def test_stalls_overlapping_each_other_are_counted_once() -> None:
    from custom_components.latency_sentinel.loop_watch import Stall

    began = dt_util.utcnow()
    ended = began + timedelta(seconds=2)
    stalls = [
        Stall(began + timedelta(seconds=1.0), 0.5, False, HUE),
        Stall(began + timedelta(seconds=1.2), 0.5, False, ZHA),
        Stall(began + timedelta(seconds=3.0), 0.5, False, HUE),
    ]
    named, seconds = commands.stall_overlap(stalls, began, ended)
    assert named in ("hue", "zha") and seconds == pytest.approx(0.7)


async def test_a_command_late_in_a_busy_day_is_still_judged(hass: HomeAssistant, loaded_entry, device) -> None:
    """The 200th stall of the day is no limit (rule LOOP-07): a stall
    after it still holds a command."""
    watch = loaded_entry.runtime_data
    for _ in range(250):
        watch.record_stall(0.2, HUE)
    device.wait = 0.8

    async def stall_while_it_waits() -> None:
        await asyncio.sleep(0.7)
        watch.record_stall(0.6, HUE)

    side = hass.async_create_task(stall_while_it_waits())
    await _send(hass, device)
    await side
    await _settle(hass)
    told = _told(loaded_entry)
    assert len(told) == 1 and told[0][1][7] == "hue", told


# --------------------------------- what held it, why, and who felt it

COMMAND_LINE = Cause(
    "command_line", None, ("subprocess.py:1943 in _execute_child", "subprocess.py:1039 in __init__"), 2,
    "entity:sensor.garage_temperature",
)


def _full_lines(loaded_entry) -> list[list[str]]:
    return [h.detail.split("|") for h in loaded_entry.runtime_data.happenings.unwritten if h.kind == commands.HELD]


async def _held_by_command_line(hass: HomeAssistant, loaded_entry, device, context: Context) -> list[str]:
    watch = loaded_entry.runtime_data
    device.wait = 0.8

    async def stall_while_it_waits() -> None:
        await asyncio.sleep(0.7)
        watch.record_stall(0.6, COMMAND_LINE)

    side = hass.async_create_task(stall_while_it_waits())
    await _send(hass, device, context)
    await side
    await _settle(hass)
    (line,) = _full_lines(loaded_entry)
    return line


async def test_a_held_command_names_what_the_stall_worked_on_why_and_the_trigger(
    hass: HomeAssistant, loaded_entry, device
) -> None:
    """Sent by a run motion set off, held by a Command Line sensor
    starting its process: the line names the sensor, the reason and the
    trigger, and says it was felt (rules AUTO-11, CAUSE-09, CAUSE-10,
    LOOP-18)."""
    context = Context()
    loaded_entry.runtime_data.automations._waiting["motion"] = _Waiting(
        "automation", "motion", None, context.id, "automation.hall_motion_light", "Hall motion light",
        dt_util.utcnow() - timedelta(seconds=1), 0.0, "state of binary_sensor.hall_motion",
    )
    line = await _held_by_command_line(hass, loaded_entry, device, context)
    assert line[2] == "automation.hall_motion_light"
    assert line[7] == "command_line"
    assert line[11:14] == ["entity:sensor.garage_temperature", "starting a process", "state of binary_sensor.hall_motion"]
    words = _command_words("ZHA", "|".join(line), {"command_line": "Command Line",
                                                  "entity:sensor.garage_temperature": "Garage temperature"})
    print(words)
    assert "held by Command Line (on Garage temperature), starting a process" in words
    assert words.endswith("; felt at a switch") or words.endswith("; felt everywhere")


async def test_a_command_a_clock_sent_is_not_said_as_felt(hass: HomeAssistant, loaded_entry, device) -> None:
    context = Context()
    loaded_entry.runtime_data.automations._waiting["night"] = _Waiting(
        "automation", "night", None, context.id, "automation.night_lights", "Night lights",
        dt_util.utcnow() - timedelta(seconds=1), 0.0, "time",
    )
    line = await _held_by_command_line(hass, loaded_entry, device, context)
    assert line[13] == "time"
    words = _command_words("ZHA", "|".join(line), {"command_line": "Command Line"})
    assert "held by Command Line" in words and "felt" not in words


async def test_a_command_a_person_sent_is_said_as_felt(hass: HomeAssistant, loaded_entry, device, hass_admin_user) -> None:
    line = await _held_by_command_line(hass, loaded_entry, device, Context(user_id=hass_admin_user.id))
    assert line[2] == commands.PERSON and line[13] == ""
    assert "felt" in _command_words("ZHA", "|".join(line), {"command_line": "Command Line"})


def test_an_older_held_line_reads_without_a_reason() -> None:
    """A line kept before the reason and the trigger were kept: an
    automation's is not said as felt; a person's still is."""
    words = _command_words("ZHA", "light.porch|device-1|automation.x|1200|10|20|500|hue|800|0|0", {"hue": "Philips Hue"})
    assert words.endswith("held by Philips Hue")
    words = _command_words("ZHA", "light.porch|device-1|person|1200|10|20|500|hue|800|0|0", {"hue": "Philips Hue"})
    assert words.endswith("held by Philips Hue; felt everywhere")


# -------------------------------------------------- every command kept

def _kept(loaded_entry) -> list[commands.KeptCommand]:
    return list(loaded_entry.runtime_data.commands.unwritten)


async def test_every_command_is_kept_however_quick(hass: HomeAssistant, loaded_entry, device, hass_admin_user) -> None:
    """A quick command no stall touched is kept with its entity, device,
    integration, who sent it and Home Assistant's part, and is not told
    (rule LOOP-19)."""
    device.wait = 0.01
    await _send(hass, device, Context(user_id=hass_admin_user.id))
    await _settle(hass)
    assert _told(loaded_entry) == []
    (kept,) = _kept(loaded_entry)
    assert (kept.entity_id, kept.device_id, kept.integration, kept.who) == ("light.porch", "device-1", "zha", "person")
    assert kept.total_ms >= 10 and kept.held_ms == 0 and kept.held_by == "" and not kept.failed
    assert kept.home_ms == kept.turn_ms + kept.running_ms


async def test_a_command_an_app_sent_is_not_a_persons(hass: HomeAssistant, loaded_entry, device, hass_admin_user) -> None:
    """Home Assistant's apps share one user, the Supervisor's: a command
    with it is an app's. Any other user is a person, as is one Home
    Assistant made for something a person uses, and one only named like
    it (rule LOOP-19)."""
    supervisor = await hass.auth.async_create_system_user(HASSIO_USER_NAME, group_ids=[GROUP_ID_ADMIN])
    cloud = await hass.auth.async_create_system_user("Home Assistant Cloud", group_ids=[GROUP_ID_ADMIN])
    alike = await hass.auth.async_create_user(HASSIO_USER_NAME, group_ids=[GROUP_ID_ADMIN])
    for user in (supervisor, hass_admin_user, cloud, alike, supervisor):
        await _send(hass, device, Context(user_id=user.id))
    await _settle(hass)
    assert [command.who for command in _kept(loaded_entry)] == ["app", "person", "person", "person", "app"]
    # Each user is asked about once.
    assert len(loaded_entry.runtime_data.commands._apps_user) == 4


async def test_a_held_command_an_app_sent_says_so_and_is_not_felt(hass: HomeAssistant, loaded_entry, device) -> None:
    supervisor = await hass.auth.async_create_system_user(HASSIO_USER_NAME, group_ids=[GROUP_ID_ADMIN])
    line = await _held_by_command_line(hass, loaded_entry, device, Context(user_id=supervisor.id))
    words = _command_words("ZHA", "|".join(line), {"command_line": "Command Line"})
    assert line[2] == commands.APP and line[13] == ""
    assert " from an app " in words and "felt" not in words


async def test_a_loop_of_commands_is_told_as_a_flood(hass: HomeAssistant, loaded_entry, device) -> None:
    """An app sending one entity a command as soon as the last has ended
    (rule LOOP-21); switched off, nothing is left counted."""
    supervisor = await hass.auth.async_create_system_user(HASSIO_USER_NAME, group_ids=[GROUP_ID_ADMIN])
    for _ in range(70):
        await _send(hass, device, Context(user_id=supervisor.id))
    await _settle(hass)
    watch = loaded_entry.runtime_data
    (line,) = [h for h in watch.happenings.unwritten if h.kind == floods.FLOOD]
    assert line.subject == "zha" and line.detail.split("|")[:5] == ["light.porch", "device-1", "app", "60", "60"]
    assert len(_kept(loaded_entry)) == 70
    watch.stop()
    assert watch.commands.floods._lately == {} and watch.commands.floods._unsub is None


async def test_a_command_is_named_by_the_action_its_own_domain_was_asked(hass: HomeAssistant, loaded_entry) -> None:
    """The action is read from Home Assistant's announcement of the call:
    one passed on to the entity's own domain, as homeassistant.turn_off
    passes on to switch.turn_off, is named by that (rule LOOP-19)."""
    entity = _Device(hass, "switch.kitchen")
    entities = {entity.entity_id: entity}

    async def switch_on(call: ServiceCall) -> None:
        await service_helper.entity_service_call(hass, entities, "async_turn_on", call)

    async def passed_on(call: ServiceCall) -> None:
        await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.kitchen"}, blocking=True,
                                       context=call.context)

    hass.services.async_register("switch", "turn_on", switch_on)
    hass.services.async_register("everything", "turn_on", passed_on)
    await hass.services.async_call("everything", "turn_on", {}, blocking=True, context=Context())
    await _settle(hass)
    (kept,) = _kept(loaded_entry)
    assert kept.service == "switch.turn_on"


def _slow_one():
    """The stand-in integration, by the name Home Assistant gives one."""
    spec = importlib.util.spec_from_file_location("custom_components.slow_one", SLOW_ONE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("way", ["waited for", "not waited for", "after a wait", "side by side", "as a reading changes"])
async def test_a_command_an_integration_sent_itself_names_it(hass: HomeAssistant, loaded_entry, device, way) -> None:
    """A command from no automation, script or person names the
    integration whose code asked for it (rule LOOP-19)."""
    slow_one = _slow_one()
    if way == "as a reading changes":
        hass.states.async_set("sensor.room", "20.0")
        slow_one.follow_the_room(hass, "sensor.room", device.entity_id)
        hass.states.async_set("sensor.room", "20.1")
        await hass.async_block_till_done()
    else:
        await {
            "waited for": slow_one.turn_on,
            "not waited for": lambda h, e: slow_one.turn_on(h, e, False),
            "after a wait": slow_one.turn_on_after_a_wait,
            "side by side": slow_one.turn_on_side_by_side,
        }[way](hass, device.entity_id)
    await _settle(hass)
    kept = _kept(loaded_entry)
    assert len(kept) == (2 if way == "side by side" else 1)
    assert {command.who for command in kept} == {"slow_one"}


async def test_a_command_passed_on_names_who_asked_first(
    hass: HomeAssistant, loaded_entry, device, hass_admin_user, monkeypatch
) -> None:
    """What passes a command on in the same context is not its sender,
    and a person or a run is named before any code (rule LOOP-19)."""
    slow_one = _slow_one()

    async def passed_on(call: ServiceCall) -> None:
        # As homeassistant.turn_on does it: each on its own, later.
        await asyncio.gather(hass.services.async_call(
            "test", "turn_on", {"entity_id": device.entity_id}, blocking=True, context=call.context))

    hass.services.async_register("everything", "turn_on", passed_on)
    by_run = Context()
    monkeypatch.setattr(loaded_entry.runtime_data.commands, "_started_by",
                        lambda context, *_: "automation.porch" if context == by_run.id else None)
    for context in (None, Context(user_id=hass_admin_user.id), by_run):
        await slow_one.turn_everything_on(hass, context)
    await _settle(hass)
    assert [command.who for command in _kept(loaded_entry)] == ["slow_one", "person", "automation.porch"]


def _running_as(module: str, source: str) -> dict:
    """Code that runs under a module's name, as an integration's does."""
    found = {"__name__": module}
    exec(compile(source, module, "exec"), found)
    return found


def test_code_that_only_passes_a_command_on_is_looked_past() -> None:
    source = "def ask(inner): return inner()"
    group = _running_as("homeassistant.components.group.light", source)["ask"]
    light = _running_as("homeassistant.components.light", source)["ask"]
    hue = _running_as("homeassistant.components.hue.v2", source)["ask"]
    script = _running_as("homeassistant.components.script", source)["ask"]
    read = commands.asking_integration
    assert read() == ""
    assert hue(lambda: group(lambda: light(read))) == "hue"
    # A run is named itself, whatever set it off.
    assert hue(lambda: script(lambda: light(read))) == ""


async def test_a_command_from_another_thread_names_it_too(hass: HomeAssistant, loaded_entry, device) -> None:
    await hass.async_add_executor_job(_slow_one().turn_on_from_a_thread, hass, device.entity_id)
    await _settle(hass)
    (kept,) = _kept(loaded_entry)
    assert kept.who == "slow_one"


async def test_an_action_is_asked_as_before(hass: HomeAssistant, loaded_entry, monkeypatch) -> None:
    """What an action is given and answers is unchanged, a fault in the
    reading never stops it, and the place is given back (rule LOOP-19)."""
    watch = loaded_entry.runtime_data
    seen = []

    async def answer(call: ServiceCall) -> dict:
        seen.append((dict(call.data), call.context, call.return_response))
        return {"said": call.data["n"]}

    hass.services.async_register("quiet", "ask", answer, supports_response=SupportsResponse.OPTIONAL)
    mine = Context()
    assert await hass.services.async_call("quiet", "ask", {"n": 1}, True, mine, None, True) == {"said": 1}
    assert await hass.services.async_call("quiet", "ask", {"n": 2}, True, None, None, True) == {"said": 2}
    assert await hass.services.async_call("quiet", "ask", {"n": 3}, blocking=True, context=mine) is None
    assert seen[0][1] is mine and seen[2][1] is mine and isinstance(seen[1][1], Context)
    with pytest.raises(ServiceNotFound):
        await hass.services.async_call("quiet", "nothing")
    assert inspect.iscoroutinefunction(ServiceRegistry.async_call)
    monkeypatch.setattr(commands, "asking_integration", lambda: 1 / 0)
    assert await hass.services.async_call("quiet", "ask", {"n": 4}, True, None, None, True) == {"said": 4}
    watch.stop()
    assert ServiceRegistry.__dict__["async_call"] is ORIGINAL_CALL


async def test_a_place_actions_are_asked_not_as_expected_is_left_alone(
    hass: HomeAssistant, loaded_entry, device, monkeypatch, caplog
) -> None:
    """Commands are timed all the same; the sender stays not known."""
    watch = loaded_entry.runtime_data.commands
    watch.uninstall()

    async def another(self, domain, service, context=None, **kwargs):
        return await ORIGINAL_CALL(self, domain, service, context=context, **kwargs)

    monkeypatch.setattr(ServiceRegistry, "async_call", another)
    loaded_entry.runtime_data._time_commands()
    loaded_entry.runtime_data._time_commands()
    assert watch.installed and watch.unreadable == [] and watch.askers_unreadable
    assert caplog.text.count("could not read where actions are asked for") == 1
    assert ServiceRegistry.__dict__["async_call"] is another
    await ORIGINAL_CALL(hass.services, "test", "turn_on", {"entity_id": device.entity_id}, True)
    await _settle(hass)
    (kept,) = _kept(loaded_entry)
    assert kept.who == ""


async def test_home_assistants_own_thermostat_is_named_when_it_turns_on_its_heater(hass: HomeAssistant, loaded_entry) -> None:
    """The real Generic Thermostat, as a reading drops (rule LOOP-19)."""
    entity = _Device(hass, "switch.heater")
    entities = {entity.entity_id: entity}

    async def switch_on(call: ServiceCall) -> None:
        await service_helper.entity_service_call(hass, entities, "async_turn_on", call)

    assert await async_setup_component(hass, "homeassistant", {})
    hass.services.async_register("switch", "turn_on", switch_on)
    hass.states.async_set("switch.heater", "off")
    hass.states.async_set("sensor.room", "22")
    assert await async_setup_component(hass, "climate", {"climate": {
        "platform": "generic_thermostat", "name": "Hall", "heater": "switch.heater", "target_sensor": "sensor.room",
        "target_temp": 21, "initial_hvac_mode": "heat"}})
    await hass.async_block_till_done()
    hass.states.async_set("sensor.room", "15")
    await hass.async_block_till_done()
    await _settle(hass)
    kept = [command for command in _kept(loaded_entry) if command.entity_id == "switch.heater"]
    assert kept and {(command.who, command.service) for command in kept} == {("generic_thermostat", "switch.turn_on")}


async def test_the_contexts_remembered_are_kept_to_a_limit(hass: HomeAssistant, loaded_entry, monkeypatch) -> None:
    monkeypatch.setattr(commands, "ACTIONS_KEPT", 3)
    watch = loaded_entry.runtime_data.commands
    hass.services.async_register("quiet", "go", lambda call: None)
    for _ in range(8):
        await hass.services.async_call("quiet", "go", {}, blocking=True)
    assert len(watch._actions) == 3
    assert len(watch._askers) == 3


def test_a_line_names_the_integration_that_sent_it() -> None:
    detail = "number.valve|d|versatile_thermostat|700|0|600|0||100|0|0"
    assert _command_words("MQTT", detail, {"versatile_thermostat": "Versatile Thermostat"}).startswith(
        "Command to number.valve from Versatile Thermostat took 0.70 s")
    assert sending_integration(detail) == "versatile_thermostat"
    for who in ("", "person", "app", "automation.porch", "script.night"):
        assert sending_integration(f"number.valve|d|{who}|700") is None


async def test_a_command_held_by_a_stall_is_kept_with_its_hold(hass: HomeAssistant, loaded_entry, device) -> None:
    await _held_by_command_line(hass, loaded_entry, device, Context())
    (kept,) = _kept(loaded_entry)
    assert kept.held_by == "command_line" and 0 < kept.held_ms <= kept.total_ms
    assert loaded_entry.runtime_data.commands.today["zha"].held == 1


async def test_a_failing_command_is_kept_as_failed(hass: HomeAssistant, loaded_entry, device) -> None:
    device.fail = True
    with pytest.raises(HomeAssistantError):
        await _send(hass, device)
    await _settle(hass)
    (kept,) = _kept(loaded_entry)
    assert kept.failed


async def test_kept_commands_wait_to_a_limit_and_the_oldest_go(
    hass: HomeAssistant, loaded_entry, device, monkeypatch
) -> None:
    monkeypatch.setattr(commands, "UNWRITTEN_AT_MOST", 2)
    device.wait = 0.0
    for _ in range(3):
        await _send(hass, device)
    await _settle(hass)
    watch = loaded_entry.runtime_data
    assert len(watch.commands.unwritten) == 2 and watch.commands.let_go == 1


async def test_keeping_a_command_lights_refresh(hass: HomeAssistant, loaded_entry, device) -> None:
    """A command kept moves the change marker, as a stall does, so an open
    dashboard can say there is new data (rule DASH-10)."""
    watch = loaded_entry.runtime_data
    before = watch.change_marker
    await _send(hass, device)
    await _settle(hass)
    assert watch.change_marker > before


async def test_todays_counts_come_back_after_a_restart(hass: HomeAssistant, loaded_entry, device) -> None:
    """The day's counts are read back from the commands kept, added to any
    counted since, so the diagnostics' day does not start again at each
    restart (rules LOOP-19, STOR-08)."""
    watch = loaded_entry.runtime_data
    device.wait = 0.0
    await _send(hass, device)
    await _settle(hass)
    await watch.async_write()
    watch.commands.today = {"zha": commands.CommandDay(2, 0, 0.1)}
    watch.commands.restore(await watch.database.async_load_command_days(dt_util.now().date()))
    assert watch.commands.today["zha"].commands == 3


async def test_the_diagnostics_carry_the_commands_waiting(hass: HomeAssistant, loaded_entry, device) -> None:
    from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics

    await _send(hass, device)
    await _settle(hass)
    diagnostics = await async_get_config_entry_diagnostics(hass, loaded_entry)
    assert diagnostics["commands_today"]["commands_waiting_to_be_written"] == 1
    assert diagnostics["commands_today"]["commands_let_go_unwritten"] == 0


async def test_a_storm_past_the_waiting_line_loses_no_command(
    hass: HomeAssistant, loaded_entry, nothing_written, device, monkeypatch
) -> None:
    """More commands at once than may wait their second: the oldest is
    judged at once, so every command is kept and none is lost uncounted
    (rule LOOP-19)."""
    monkeypatch.setattr(commands, "WAITING_AT_MOST", 3)
    device.wait = 0.0
    for _ in range(8):
        await _send(hass, device)
    watch = loaded_entry.runtime_data
    assert len(watch.commands.unwritten) == 5 and len(watch.commands._ended) == 3
    await _settle(hass)
    assert len(watch.commands.unwritten) == 8 and watch.commands.let_go == 0
