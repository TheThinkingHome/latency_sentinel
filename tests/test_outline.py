# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_outline.py, Version: 0.1.0 (2026-12-24), build 3

"""The stall outline, timed: the state saved and the template rendered
inside a stall, each named and timed, names only, kept with the stall
and given back when monitoring stops (rule CAUSE-11)."""

from __future__ import annotations

import asyncio
import gc
import json
import socket
import sqlite3
import threading
import time
import weakref
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, StateMachine, callback
from homeassistant.helpers.condition import async_template
from homeassistant.helpers.event import TrackTemplate, async_track_template_result
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.latency_sentinel.const import DOMAIN, NAME
from custom_components.latency_sentinel.database import FILE, FOLDER, LAYOUT_VERSION
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics
from custom_components.latency_sentinel.watchdog import Sighting
from custom_components.latency_sentinel.outline import (
    AUTOMATION,
    GARBAGE,
    MORE,
    SCRIPT_STEP,
    STATE,
    STEPS_KEPT,
    TEMPLATE,
    UNSEEN,
    Steps,
    sampled_outline,
)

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


def _seen(began: float, ended: float) -> Sighting:
    """A stall seen from its start to its end."""
    return Sighting(began - 0.1, began, ended, ended + 0.1)


def _hold(seconds: float) -> None:
    """Hold the loop, as an integration's own code does."""
    until = time.perf_counter() + seconds
    while time.perf_counter() < until:
        pass


def _track_slow_template(hass: HomeAssistant) -> Average:
    owner = Average()
    template = Template("{{ states('sensor.boiler_tank') }} {{ slow }}", hass)
    async_track_template_result(hass, [TrackTemplate(template, {"slow": Slow()})], owner.updated)
    return owner


async def _stall_now(hass: HomeAssistant, watch, seconds: float) -> None:
    """Report the stall the watchdog would have seen."""
    now = time.monotonic()
    watch._stall_ended(seconds, [], sighting=Sighting(now - seconds - 0.2, now - seconds, now, now))
    await hass.async_block_till_done()


@pytest.mark.usefixtures("only_told_stalls")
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


@pytest.mark.usefixtures("only_told_stalls")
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


@pytest.mark.usefixtures("only_told_stalls")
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


@pytest.mark.usefixtures("only_told_stalls")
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


@pytest.mark.usefixtures("only_told_stalls")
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


async def _amid_other_work(hass: HomeAssistant, watch, held, wait: float = 0.6) -> list:
    """Run a piece of work that holds the loop, with other work saving
    states of its own just before it and just after."""

    @callback
    def listen(event) -> None:
        if event.data["entity_id"].startswith(("sensor.other", "sensor.own")):
            _hold(0.004)

    hass.bus.async_listen("state_changed", listen)
    await asyncio.sleep(0.35)
    seen = len(watch.today_stalls)
    for index in range(6):
        hass.loop.call_soon(hass.states.async_set, f"sensor.other_{index}", "1")
    hass.loop.call_soon(held)
    for index in range(6, 12):
        hass.loop.call_soon(hass.states.async_set, f"sensor.other_{index}", "1")
    await asyncio.sleep(wait)
    return watch.today_stalls[seen:]


async def test_other_work_just_before_and_after_is_left_out(hass: HomeAssistant, loaded_entry) -> None:
    """Chauffage, in issue 5: a stall that was all its own code was drawn
    with the boiler, the UPS and the shed under it, which Home Assistant
    had saved just before and just after (rule CAUSE-11)."""
    (stall,) = await _amid_other_work(hass, loaded_entry.runtime_data, lambda: _hold(0.3))
    assert stall.outline is None


async def test_only_its_own_steps_are_drawn(hass: HomeAssistant, loaded_entry) -> None:
    def held() -> None:
        for index in range(4):
            hass.states.async_set(f"sensor.own_{index}", "1")
        _hold(0.28)

    (stall,) = await _amid_other_work(hass, loaded_entry.runtime_data, held)
    assert [row[2] for row in stall.outline if not row[1].startswith(MORE)] == [f"sensor.own_{index}" for index in range(4)]


async def test_a_flood_of_short_steps_is_counted_with_its_own_work(hass: HomeAssistant, loaded_entry) -> None:
    """Whose work the short steps are is read once many come at once, so
    a flood just before the stall is not counted in it."""

    @callback
    def listen(event) -> None:
        if event.data["entity_id"].startswith("sensor.tiny"):
            _hold(0.0003)

    hass.bus.async_listen("state_changed", listen)
    for index in range(150):
        hass.loop.call_soon(hass.states.async_set, f"sensor.tiny_before_{index}", "1")

    def held() -> None:
        for index in range(700):
            hass.states.async_set(f"sensor.tiny_{index}", "1")

    await asyncio.sleep(0.35)
    watch = loaded_entry.runtime_data
    seen = len(watch.today_stalls)
    for index in range(150):
        hass.loop.call_soon(hass.states.async_set, f"sensor.tiny_before_{index}", "2")
    hass.loop.call_soon(held)
    await asyncio.sleep(0.8)
    stall = max(watch.today_stalls[seen:], key=lambda one: one.seconds)
    counted = sum(int(row[2]) if row[1] == MORE + STATE else 1 for row in stall.outline if row[1].endswith(STATE))
    assert 600 <= counted <= 790, stall.outline


async def test_two_stalls_back_to_back_keep_their_own_steps_and_times(hass: HomeAssistant, loaded_entry) -> None:
    """The first stall's report waits behind the second: it is stamped
    with when it ended, not when its report was heard (rule LOOP-09)."""
    times: dict[str, tuple[float, float]] = {}

    def work(name: str) -> None:
        began = time.time()
        hass.states.async_set(f"sensor.own_{name}", "1")
        _hold(0.3)
        times[name] = began, time.time()

    def both() -> None:
        hass.loop.call_soon(work, "second")
        work("first")

    first, second = await _amid_other_work(hass, loaded_entry.runtime_data, both, 0.9)
    for stall, name in ((first, "first"), (second, "second")):
        assert [row[2] for row in stall.outline if row[1] == STATE] == [f"sensor.own_{name}"]
        assert abs(stall.ended.timestamp() - times[name][1]) < 0.09
        assert abs(stall.seconds - (times[name][1] - times[name][0])) < 0.12


def test_a_stall_is_never_shorter_than_its_own_steps() -> None:
    """Its looks bound it to within half a look; its steps say exactly."""
    steps = Steps()
    steps.kept.append((10.02, 10.38, 0, STATE, "sensor.boiler", None))
    sighting = Sighting(10.0, 10.1, 10.3, 10.4)
    assert steps.span(sighting, None) == (sighting.began, sighting.ended)

    class Work:
        pass

    work = Work()
    steps.kept.append((10.02, 10.38, 0, STATE, "sensor.boiler", (weakref.ref(work), 9.9)))
    assert steps.span(sighting, (work, 9.9)) == (10.02, 10.38)


def test_the_same_work_in_another_turn_of_the_loop_is_other_work() -> None:
    """One handle runs each message a connection reads, a turn apart."""
    class Work:
        pass

    steps, work = Steps(), Work()
    steps.kept.extend([
        (10.02, 10.05, 0, STATE, "sensor.earlier", (weakref.ref(work), 10.01)),
        (10.08, 10.38, 0, STATE, "sensor.slow", (weakref.ref(work), 10.07)),
    ])
    sighting = Sighting(10.0, 10.1, 10.3, 10.4)
    assert steps.span(sighting, (work, 10.07)) == (sighting.began, 10.38)
    assert steps.span(sighting, (work, 10.01)) == (10.02, sighting.ended)
    assert [row[2] for row in steps.outline(0.3, sighting, (work, 10.07))] == ["sensor.slow"]


def test_a_state_saved_from_another_thread_is_not_timed() -> None:
    """Some integrations save states from a worker thread. One that began
    before the loop's own step and ended inside it left every later step
    under a step that was not there, so no stall had any (rule CAUSE-11)."""
    steps = Steps()
    steps.loop_thread_id = threading.get_ident()
    inside, go_on = threading.Event(), threading.Event()

    def save(_machine, entity_id: str) -> None:
        if entity_id == "sensor.from_a_thread":
            inside.set()
            go_on.wait(5)
        else:
            go_on.set()
            thread.join(5)

    timed = steps._state_timed(save)
    thread = threading.Thread(target=timed, args=(None, "sensor.from_a_thread"))
    thread.start()
    assert inside.wait(5)
    timed(None, "sensor.from_the_loop")
    assert (steps.depth, steps.calls) == (0, 1)


async def test_a_connections_earlier_messages_are_not_in_its_stall(hass: HomeAssistant, loaded_entry) -> None:
    """Two messages read a moment apart from one connection, the second
    slow: the stall is the second's alone (rule CAUSE-11)."""
    watch = loaded_entry.runtime_data
    ours, theirs = socket.socketpair()
    for end in (ours, theirs):
        end.setblocking(False)
    held: list[float] = []

    @callback
    def listen(event) -> None:
        until = time.perf_counter() + {"sensor.earlier": 0.03, "sensor.slow": 0.35}.get(event.data["entity_id"], 0.0)
        while time.perf_counter() < until:
            pass

    def read() -> None:
        name = "sensor.slow" if ours.recv(1) == b"s" else "sensor.earlier"
        began = time.monotonic()
        hass.states.async_set(name, str(began))
        if name == "sensor.slow":
            held.append(time.monotonic() - began)

    hass.bus.async_listen("state_changed", listen)
    hass.loop.add_reader(ours, read)
    try:
        for _ in range(3):
            await asyncio.sleep(0.4)
            for message in (b"e", b"e", b"s"):
                theirs.send(message)
                await asyncio.sleep(0.035)
            await asyncio.sleep(0.4)
    finally:
        hass.loop.remove_reader(ours)
        ours.close()
        theirs.close()
    named = [
        {row[2] for row in stall.outline} for stall in watch.today_stalls
        if stall.outline and any(row[2] == "sensor.slow" for row in stall.outline)
    ]
    assert len(held) == 3 and len(named) == 3
    assert not any("sensor.earlier" in names for names in named), named


def test_with_its_work_unread_only_what_ran_while_it_was_seen_is_taken() -> None:
    steps = Steps()
    steps.kept.extend([
        (10.00, 10.05, 0, TEMPLATE, "sensor.earlier", None),
        (10.15, 10.31, 0, STATE, "sensor.boiler_tank", None),
        (10.16, 10.30, 1, TEMPLATE, "sensor.boiler_average", None),
        (10.36, 10.39, 0, STATE, "sensor.later", None),
    ])
    outline = steps.outline(0.2, Sighting(10.0, 10.1, 10.3, 10.4))
    assert [row[:3] for row in outline] == [(0, STATE, "sensor.boiler_tank"), (1, TEMPLATE, "sensor.boiler_average")]


async def test_a_dashboards_template_and_a_condition_are_named(
    hass: HomeAssistant, loaded_entry, hass_ws_client
) -> None:
    """A card's template belongs to no entity: it is an open dashboard's.
    A condition's is a condition's, though nothing tracks it."""
    watch = loaded_entry.runtime_data
    hass.states.async_set("sensor.pump", "1")
    client = await hass_ws_client(hass)
    slow = "{% for i in range(90000) %}{% set x = i * i %}{% endfor %}"
    await client.send_json_auto_id({"type": "render_template", "template": slow + "{{ states('sensor.pump') }}"})
    await asyncio.sleep(0.4)
    watch.steps.kept.clear()
    hass.states.async_set("sensor.pump", "2")
    await asyncio.sleep(0.3)
    assert (TEMPLATE, "an open dashboard") in [(step[3], step[4]) for step in watch.steps.kept]
    watch.steps.kept.clear()
    async_template(hass, Template(slow + "{{ is_state('sensor.pump', '2') }}", hass))
    assert (TEMPLATE, "a template condition") in [(step[3], step[4]) for step in watch.steps.kept]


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


@pytest.mark.usefixtures("only_told_stalls")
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


# ------------------------------------------- many steps, counted and quick


def _burst(steps, number: int, seconds: float) -> float:
    """Many states saved one after another; when the last one ended."""
    at = 1000.0
    for index in range(number):
        steps._hold(at, at + seconds, 0, STATE, f"sensor.meter_{index}")
        at += seconds
    return at


def test_the_steps_past_the_longest_listed_are_counted_and_timed_in_one_row() -> None:
    """150 states of 2 ms: 40 listed by name, the rest in one row, so
    none of their time is called the integration's own code (rule
    CAUSE-11)."""
    steps = Steps()
    ended = _burst(steps, 150, 0.002)
    outline = steps.outline(0.3, _seen(1000.0, ended))
    assert outline is not None
    assert len(outline) == 41
    assert outline[-1] == (0, MORE + STATE, "110", 0.22)
    assert abs(sum(row[3] for row in outline) - 0.3) < 0.002


async def test_steps_under_a_millisecond_are_counted_together(hass: HomeAssistant, loaded_entry) -> None:
    """Hundreds of states saved in a third of a millisecond each hold
    Home Assistant together: one row says how many and how long. Python
    collects its garbage inside one of them, as it may at any time: that
    row is part of the state's, so only the outermost rows are added up."""
    watch = loaded_entry.runtime_data

    @callback
    def listen(event) -> None:
        if event.data["entity_id"] == "sensor.meter_150":
            gc.collect()
        until = time.perf_counter() + 0.0003
        while time.perf_counter() < until:
            pass

    await asyncio.sleep(0.3)
    hass.bus.async_listen("state_changed", listen)
    began = time.monotonic()
    for index in range(300):
        hass.states.async_set(f"sensor.meter_{index}", "1")
    seconds = time.monotonic() - began
    outline = watch.steps.outline(seconds, _seen(began, time.monotonic()))
    assert outline is not None
    more = {row[1]: row for row in outline if row[1].startswith(MORE)}
    listed = sum(1 for row in outline if row[1] == STATE)
    assert int(more[MORE + STATE][2]) + listed >= 300
    outermost = sum(row[3] for row in outline if row[0] == 0)
    assert seconds * 0.9 < outermost <= seconds + 0.001


def test_a_long_stall_of_many_steps_is_worked_out_at_once() -> None:
    """Working out an outline runs on the event loop, so it must never be
    a stall of its own: a minute of samples, each different, and more
    timed steps than are kept."""
    steps = Steps()
    ended = _burst(steps, STEPS_KEPT + 2000, 0.0012)
    began = time.thread_time()
    outline = steps.outline(ended - 1000.0, _seen(1000.0, ended))
    timed = time.thread_time() - began
    samples = [(0.01, ((STATE, f"sensor.a{i}"), (TEMPLATE, f"sensor.b{i}"))) for i in range(6000)]
    began = time.thread_time()
    sampled = sampled_outline(samples, 60.0)
    assert timed < 0.05
    assert time.thread_time() - began < 0.1
    # Those let go, for want of room, are still counted.
    assert outline is not None and sampled is not None
    assert outline[-1][:3] == (0, MORE + STATE, str(STEPS_KEPT + 2000 - 40))
    assert abs(sum(row[3] for row in outline) - (ended - 1000.0)) < 0.01
    assert sampled[-1][:3] == (0, MORE + STATE, str(6000 - 20))


def test_a_step_listed_has_the_step_it_ran_in_listed_too() -> None:
    steps = Steps()
    at = 1000.0
    for index in range(60):
        taken = 0.002 + index * 0.001
        steps._hold(at + 0.0001, at + taken - 0.0001, 1, TEMPLATE, f"sensor.t{index}")
        steps._hold(at, at + taken, 0, STATE, f"sensor.s{index}")
        at += taken
    outline = steps.outline(at - 1000.0, _seen(1000.0, at))
    assert outline is not None
    assert [row[0] for row in outline[:-1]] == [0, 1] * 20
    assert outline[0][2] == "sensor.s40"
    assert outline[-1][:3] == (0, MORE + STATE, "40")


async def test_garbage_collection_on_the_loop_is_a_step_of_its_own(hass: HomeAssistant, loaded_entry) -> None:
    """Python's garbage collection inside a stall is no integration's own
    work: it is a step where it ran, under the state being saved; one on
    another thread is not the loop's (rule CAUSE-11)."""
    watch = loaded_entry.runtime_data
    clock = watch.watchdog.cleanups

    @callback
    def collect(_event) -> None:
        clock("start", {"generation": 2})
        time.sleep(0.03)
        clock("stop", {"generation": 2})

    hass.bus.async_listen("state_changed", collect)
    watch.steps.kept.clear()
    began = time.monotonic()
    hass.states.async_set("sensor.meter", "1")
    seconds = time.monotonic() - began
    outline = watch.steps.outline(seconds, _seen(began, time.monotonic()))
    assert [row[:3] for row in outline if row[3] >= 0.02] == [(0, STATE, "sensor.meter"), (1, GARBAGE, None)]
    watch.steps.kept.clear()
    await hass.async_add_executor_job(collect, None)
    assert not [step for step in watch.steps.kept if step[3] == GARBAGE]


def test_a_sampled_outline_says_garbage_collection_apart_from_what_was_not_seen() -> None:
    """No sample is taken while Python collects garbage, so its time is
    known only from Python's own report."""
    samples = [(0.01, ((STATE, "sensor.boiler_tank"),))] * 5
    assert sampled_outline(samples, 0.4, 0.25) == [
        (0, UNSEEN, None, 0.1), (0, GARBAGE, None, 0.25), (0, STATE, "sensor.boiler_tank", 0.05)]


def test_a_damaged_outline_in_the_file_is_left_out() -> None:
    from custom_components.latency_sentinel.database import _outline_from  # noqa: PLC0415

    assert _outline_from('[[0, "state", 5, 0.1], [0, "state", "a.b", "x"], [0, "state", "a.b", 0.1]]') == (
        [[0, "state", "a.b", 0.1]], "timed")
    assert _outline_from('[[0, "state", "a.b", "x"]]') == (None, None)
