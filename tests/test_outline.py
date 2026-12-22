# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_outline.py, Version: 0.0.9 (2026-12-21)

"""The stall outline, timed: the state saved and the template rendered
inside a stall, each named and timed, names only, kept with the stall
and given back when monitoring stops (rule CAUSE-11)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from pathlib import Path

from homeassistant.core import HomeAssistant, ServiceCall, StateMachine, callback
from homeassistant.helpers.event import TrackTemplate, async_track_template_result
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.latency_sentinel.const import DOMAIN, NAME
from custom_components.latency_sentinel.database import FILE, FOLDER, LAYOUT_VERSION
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics
from custom_components.latency_sentinel.outline import AUTOMATION, SCRIPT_STEP, STATE, TEMPLATE

HOLD_SECONDS = 0.15


class Slow:
    """A template variable that holds the loop while it is printed, as a
    template working through many entities does."""

    def __str__(self) -> str:
        time.sleep(HOLD_SECONDS)
        return "done"


class Average:
    """Stands in for a template sensor: its tracker calls its method."""

    entity_id = "sensor.boiler_average"

    def __init__(self) -> None:
        self.results: list = []

    def updated(self, event, updates) -> None:
        self.results.append(updates)


def _track_slow_template(hass: HomeAssistant) -> Average:
    owner = Average()
    template = Template("{{ states('sensor.boiler_tank') }} {{ slow }}", hass)
    async_track_template_result(hass, [TrackTemplate(template, {"slow": Slow()})], owner.updated)
    return owner


async def _stall_now(hass: HomeAssistant, watch, seconds: float) -> None:
    """Report the stall the watchdog would have seen."""
    watch._stall_ended(seconds, [])
    await hass.async_block_till_done()


async def test_a_template_rendered_inside_a_state_saved_is_in_the_outline(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    _track_slow_template(hass)
    await hass.async_block_till_done()
    watch.steps.kept.clear()
    hass.states.async_set("sensor.boiler_tank", "61")
    await _stall_now(hass, watch, HOLD_SECONDS)
    outline = watch.today_stalls[-1].outline
    assert outline is not None
    (saved_depth, saved_kind, saved_name, saved_seconds), (depth, kind, name, seconds) = outline
    assert (saved_depth, saved_kind, saved_name) == (0, STATE, "sensor.boiler_tank")
    assert (depth, kind, name) == (1, TEMPLATE, "sensor.boiler_average")
    assert seconds >= HOLD_SECONDS
    assert saved_seconds >= seconds


async def test_steps_under_a_millisecond_are_not_kept(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    watch.steps.kept.clear()
    calls = watch.steps.calls
    for number in range(20):
        hass.states.async_set("sensor.quick", str(number))
    assert watch.steps.calls >= calls + 20
    assert not watch.steps.kept
    await _stall_now(hass, watch, 0.2)
    assert watch.today_stalls[-1].outline is None


async def test_the_outline_holds_names_only(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    _track_slow_template(hass)
    await hass.async_block_till_done()
    hass.states.async_set("sensor.boiler_tank", "secret value 1234")
    await _stall_now(hass, watch, HOLD_SECONDS)
    text = json.dumps(watch.today_stalls[-1].outline)
    assert "secret" not in text
    assert "states(" not in text
    assert "slow" not in text


async def test_monitoring_off_gives_each_place_back(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    assert watch.steps.installed
    assert StateMachine.__dict__["async_set_internal"].__wrapped__ is not None
    watch.stop()
    assert not hasattr(StateMachine.__dict__["async_set_internal"], "__wrapped__")
    assert not hasattr(Template.__dict__["async_render_to_info"], "__wrapped__")
    assert not watch.steps.kept
    watch.start()
    assert watch.steps.installed


async def test_the_outline_survives_a_restart(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    _track_slow_template(hass)
    await hass.async_block_till_done()
    hass.states.async_set("sensor.boiler_tank", "62")
    await _stall_now(hass, watch, HOLD_SECONDS)
    kept = watch.today_stalls[-1].outline
    await watch.async_write()
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    with sqlite3.connect(Path(hass.config.path(FOLDER)) / FILE) as connection:
        (row,) = connection.execute("SELECT outline FROM stalls").fetchall()
    connection.close()
    stored = json.loads(row[0])
    assert stored["mode"] == "timed"
    assert [tuple(step) for step in stored["steps"]] == list(kept)
    assert await hass.config_entries.async_setup(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert loaded_entry.runtime_data.today_stalls[-1].outline == kept


async def test_a_file_of_the_seventeenth_layout_is_brought_up_to_date(hass: HomeAssistant) -> None:
    """A file kept before stalls had an outline: its stalls gain one,
    empty, and keep all they held (rule STOR-10)."""
    entry = MockConfigEntry(domain=DOMAIN, title=NAME)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    watch = entry.runtime_data
    watch._stall_ended(0.3, [])
    await watch.async_write()
    assert await hass.config_entries.async_unload(entry.entry_id)
    path = Path(hass.config.path(FOLDER)) / FILE
    with sqlite3.connect(path) as connection:
        connection.execute("ALTER TABLE stalls DROP COLUMN outline")
        connection.execute("UPDATE meta SET value = '17' WHERE key = 'layout'")
    connection.close()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    with sqlite3.connect(path) as connection:
        layout = connection.execute("SELECT value FROM meta WHERE key = 'layout'").fetchone()[0]
        rows = connection.execute("SELECT seconds, outline FROM stalls").fetchall()
    connection.close()
    assert layout == str(LAYOUT_VERSION)
    assert rows == [(0.3, None)]
    assert entry.runtime_data.today_stalls[-1].outline is None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_the_diagnostics_show_the_outline_and_its_cost(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    _track_slow_template(hass)
    await hass.async_block_till_done()
    hass.states.async_set("sensor.boiler_tank", "63")
    await _stall_now(hass, watch, HOLD_SECONDS)
    found = await async_get_config_entry_diagnostics(hass, loaded_entry)
    listed = found["today_stalls"]["stalls"][-1]
    assert [step["name"] for step in listed["outline"]] == ["sensor.boiler_tank", "sensor.boiler_average"]
    cost = found["own_cost"]["outline_steps"]
    assert cost["timing"] is True
    assert cost["calls_timed"] >= 1
    assert cost["microseconds_a_call"] > 0
    assert cost["processor_milliseconds"] > 0
    assert "reading_processor" in found["set_up"]["opening_and_reading_today_back_seconds"]


async def test_a_step_from_the_work_before_the_stall_is_left_out(hass: HomeAssistant, loaded_entry) -> None:
    """The window reaches a look before the stall, so a step from the
    work before it can fall inside: only the newest outermost steps that
    fit in the stall are taken (rule CAUSE-11)."""
    steps = loaded_entry.runtime_data.steps
    steps.kept.clear()
    steps.kept.extend([
        (10.00, 10.15, 0, TEMPLATE, "sensor.earlier"),
        (10.20, 10.36, 0, STATE, "sensor.boiler_tank"),
        (10.21, 10.35, 1, TEMPLATE, "sensor.boiler_average"),
    ])
    outline = steps.outline(9.9, 10.40, 0.16, 0.1)
    assert [name for _, _, name, _ in outline] == ["sensor.boiler_tank", "sensor.boiler_average"]
    assert [depth for depth, *_ in outline] == [0, 1]


# ------------------------------------------------------------ sampled


def test_a_sampled_outline_says_what_was_not_seen_and_each_step_in_order() -> None:
    """Each hand-off point once, in the order first seen, inner under
    outer, with the time it was seen; first the time not seen."""
    from custom_components.latency_sentinel.outline import UNSEEN, sampled_outline  # noqa: PLC0415

    tank = (STATE, "sensor.boiler_tank")
    average = (TEMPLATE, "sensor.boiler_average")
    samples = [(0.01, ()), (0.01, (tank,)), (0.01, (tank, average)), (0.01, (tank, average)), (0.01, (tank,))]
    outline = sampled_outline(samples, 0.15)
    assert outline == [
        (0, UNSEEN, None, 0.1),
        (0, STATE, "sensor.boiler_tank", 0.04),
        (1, TEMPLATE, "sensor.boiler_average", 0.02),
    ]
    assert sampled_outline([], 0.2) is None


async def test_a_sampled_stall_names_the_template_inside_it(hass: HomeAssistant, loaded_entry) -> None:
    """With the outline sampled, nothing is timed; the watchdog reads the
    stalled loop's stack and the stall's outline names the state saved
    and the template rendered inside it, and what it did not see
    (rules BUD-11, CAUSE-11)."""
    import asyncio  # noqa: PLC0415

    from custom_components.latency_sentinel.outline import UNSEEN  # noqa: PLC0415

    watch = loaded_entry.runtime_data
    watch.set_outline("sampled")
    assert watch.watchdog.sampling
    assert not watch.steps.installed
    owner = Average()
    template = Template("{{ states('sensor.boiler_tank') }} {{ slow }}", hass)

    class Slower:
        """Busy, as a template working through many entities is: a loop
        that only sleeps uses no processor time, and the watchdog reads a
        loop doing no work only every third look (rule LOOP-09)."""

        def __str__(self) -> str:
            ends = time.perf_counter() + 0.6
            while time.perf_counter() < ends:
                pass
            return "done"

    async_track_template_result(hass, [TrackTemplate(template, {"slow": Slower()})], owner.updated)
    await hass.async_block_till_done()
    await asyncio.sleep(0.3)
    hass.states.async_set("sensor.boiler_tank", "64")
    for _ in range(20):
        await asyncio.sleep(0.1)
        await hass.async_block_till_done()
        stall = next((s for s in reversed(watch.today_stalls) if s.outline_mode == "sampled"), None)
        if stall is not None:
            break
    assert stall is not None, [(s.seconds, s.outline_mode) for s in watch.today_stalls]
    kinds = [(depth, kind, name) for depth, kind, name, _ in stall.outline]
    assert kinds[0] == (0, UNSEEN, None)
    assert (0, STATE, "sensor.boiler_tank") in kinds
    assert (1, TEMPLATE, "sensor.boiler_average") in kinds
    seen = {name: seconds for _, _, name, seconds in stall.outline}
    assert seen["sensor.boiler_average"] >= 0.3
    assert seen[None] <= 2 * watch.watchdog.look + 0.05
    assert watch.steps.calls == 0 or not watch.steps.kept


STEP_HOLD_SECONDS = 0.12


async def _boiler_check(hass: HomeAssistant) -> None:
    """An automation with two steps that hold the loop and a wait between
    them."""

    @callback
    def hold(call: ServiceCall) -> None:
        time.sleep(STEP_HOLD_SECONDS)

    hass.services.async_register("ls_test", "hold", hold)
    assert await async_setup_component(hass, "automation", {"automation": [{
        "alias": "Boiler check", "id": "boiler_check",
        "triggers": [{"trigger": "event", "event_type": "boiler"}],
        "actions": [{"action": "ls_test.hold"}, {"delay": {"milliseconds": 250}},
                    {"alias": "Second hold", "action": "ls_test.hold"}],
    }]})
    await hass.async_block_till_done()


async def test_an_automation_and_its_steps_are_timed_without_their_waits(hass: HomeAssistant, loaded_entry) -> None:
    """Each stretch of an automation and of each of its steps between two
    waits is a step: the automation by its entity, each step by the
    automation's name, its number and its action; the wait is never
    counted (rule CAUSE-11). Home Assistant runs the actions in a task of
    their own, so a step is not inside its automation's stretch."""
    watch = loaded_entry.runtime_data
    await _boiler_check(hass)
    watch.steps.kept.clear()
    hass.bus.async_fire("boiler")
    await asyncio.sleep(0.4)
    await hass.async_block_till_done()
    kept = list(watch.steps.kept)
    automations = [step for step in kept if step[3] == AUTOMATION]
    script_steps = [step for step in kept if step[3] == SCRIPT_STEP]
    assert {step[4] for step in automations} == {"automation.boiler_check"}
    holds = [step for step in script_steps if not step[4].endswith("delay")]
    assert [step[4] for step in holds] == ["Boiler check, step 1: ls_test.hold", "Boiler check, step 3: Second hold"]
    assert all(STEP_HOLD_SECONDS <= ended - began < 0.25 for began, ended, *_ in holds)
    assert all(ended - began < 0.25 for began, ended, *_ in script_steps + automations), "the wait is not counted"


async def test_a_stall_inside_an_automation_names_it_and_its_step(hass: HomeAssistant, loaded_entry) -> None:
    """The outline of a stall an automation's step held names the step,
    with the automation it belongs to (rule CAUSE-11)."""
    watch = loaded_entry.runtime_data
    await _boiler_check(hass)
    hass.bus.async_fire("boiler")
    await asyncio.sleep(0.4)
    await hass.async_block_till_done()
    await _stall_now(hass, watch, STEP_HOLD_SECONDS)
    outline = watch.today_stalls[-1].outline
    assert outline is not None
    kinds = [(depth, kind, name) for depth, kind, name, _seconds in outline]
    assert (0, SCRIPT_STEP, "Boiler check, step 3: Second hold") in kinds, kinds


async def test_monitoring_off_gives_the_automation_places_back(hass: HomeAssistant, loaded_entry) -> None:
    from homeassistant.components.automation import AutomationEntity
    from homeassistant.helpers.script import _ScriptRun

    watch = loaded_entry.runtime_data
    assert hasattr(AutomationEntity.__dict__["async_trigger"], "__wrapped__")
    assert hasattr(_ScriptRun.__dict__["_async_step"], "__wrapped__")
    watch.stop()
    assert not hasattr(AutomationEntity.__dict__["async_trigger"], "__wrapped__")
    assert not hasattr(_ScriptRun.__dict__["_async_step"], "__wrapped__")
    watch.start()


def test_a_script_step_is_named_by_its_alias_its_action_or_its_kind() -> None:
    from custom_components.latency_sentinel.outline import script_step_name

    class Script:
        name = "Morning"

    class Run:
        _script = Script()
        _step = 1
        _action: dict = {}

    run = Run()
    run._action = {"alias": "Lights up", "action": "light.turn_on"}
    assert script_step_name(run) == "Morning, step 2: Lights up"
    run._action = {"action": "light.turn_on", "data": {"brightness": 200}}
    assert script_step_name(run) == "Morning, step 2: light.turn_on"
    run._action = {"delay": {"seconds": 5}}
    assert script_step_name(run) == "Morning, step 2: delay"
    assert script_step_name(object()) is None


async def test_a_sampled_stack_names_the_script_step_it_is_in(hass: HomeAssistant, loaded_entry) -> None:
    """Sampled, a step of an automation's actions is named the same way
    as when timed (rule CAUSE-11)."""
    import sys

    from custom_components.latency_sentinel.outline import hand_offs

    seen: list = []

    @callback
    def look(call: ServiceCall) -> None:
        seen.append(hand_offs(sys._getframe()))

    hass.services.async_register("ls_test", "look", look)
    assert await async_setup_component(hass, "automation", {"automation": [{
        "alias": "Porch look", "id": "porch_look",
        "triggers": [{"trigger": "event", "event_type": "porch"}],
        "actions": [{"action": "ls_test.look"}],
    }]})
    await hass.async_block_till_done()
    hass.bus.async_fire("porch")
    await hass.async_block_till_done()
    assert seen and (SCRIPT_STEP, "Porch look, step 1: ls_test.look") in seen[0], seen
