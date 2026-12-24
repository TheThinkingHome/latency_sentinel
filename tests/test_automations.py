# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_automations.py, Version: 0.1.0 (2026-12-24), build 3

"""Late automations: each run timed in stages from Home Assistant's own
trace, waiting on purpose left out, judged against its own normal, kept,
and explained by any stall that held it up (rules AUTO-01 to AUTO-08);
and the two steps the budget cuts the timing back by (rule BUD-05)."""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
import importlib.util
import pathlib

import pytest
from homeassistant.components.automation import EVENT_AUTOMATION_TRIGGERED as HA_EVENT
from homeassistant.components.trace.const import DATA_TRACE
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.latency_sentinel import automations
from custom_components.latency_sentinel.const import (
    AUTOMATIONS_FULL,
    AUTOMATIONS_PAUSED,
    AUTOMATIONS_STALLED_ONLY,
)
from custom_components.latency_sentinel.automations import (
    EVENT_AUTOMATION_TRIGGERED,
    FEWEST_RUNS_FOR_NORMAL,
    TRACE_DATA,
    step_kind,
)
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics

SLOW_ONE = pathlib.Path(__file__).parent / "fixtures" / "custom_components" / "slow_one" / "__init__.py"
STALLED = "sensor.latency_sentinel_automations_delayed_or_delaying_today"


def _slow_one():
    spec = importlib.util.spec_from_file_location("slow_one_stand_in", SLOW_ONE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def read_quickly(monkeypatch):
    """Read a finished run's trace 50 ms after it starts, not 5 s, once
    it has been finished 0.3 s, not 1 s."""
    monkeypatch.setattr(automations, "READ_AFTER_SECONDS", 0.05)
    monkeypatch.setattr(automations, "SETTLED_SECONDS", 0.3)


@pytest.fixture
async def slow_service(hass: HomeAssistant):
    """A command that takes as long as the test asks: `test.slow`."""
    how_long = {"seconds": 0.0, "hold": 0.0}

    async def handle(call: ServiceCall) -> None:
        if how_long["hold"]:
            _slow_one().hold_the_loop(how_long["hold"])
        await asyncio.sleep(call.data.get("seconds", how_long["seconds"]))

    hass.services.async_register("test", "slow", handle)
    return how_long


async def _automations(hass: HomeAssistant, *configs: dict) -> None:
    assert await async_setup_component(hass, "automation", {"automation": list(configs)})
    await hass.async_block_till_done()


def _automation(item_id: str | None, actions: list[dict], **extra) -> dict:
    config = {"alias": f"Test {item_id}", "triggers": [{"trigger": "event", "event_type": "ls_test"}], "actions": actions}
    if item_id is not None:
        config["id"] = item_id
    config.update(extra)
    return config


async def _run(hass: HomeAssistant, wait: float = 0.5) -> None:
    hass.bus.async_fire("ls_test")
    await hass.async_block_till_done()
    await asyncio.sleep(wait)
    await hass.async_block_till_done()


async def test_home_assistants_names_are_the_ones_read(hass: HomeAssistant) -> None:
    assert EVENT_AUTOMATION_TRIGGERED == HA_EVENT
    assert TRACE_DATA == DATA_TRACE


async def test_a_run_is_timed_in_stages(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    await _automations(hass, _automation("one", [{"action": "test.slow"}]))
    slow_service["seconds"] = 0.15
    await _run(hass, 0.7)
    watch = loaded_entry.runtime_data.automations
    assert watch.runs_today == 1
    run = watch.slowest_today
    assert run.entity_id == "automation.test_one"
    assert run.trigger_seconds is not None and 0 <= run.trigger_seconds < 0.05
    assert 0 <= run.conditions_seconds < 0.05
    assert 0.14 <= run.actions_seconds < 0.3
    assert run.slowest.kind == "test.slow"
    assert run.slowest.path == "action/0"
    assert 0.14 <= run.own_seconds < 0.35
    assert run.delayed_by == [] and run.delaying == []


async def test_waiting_on_purpose_is_not_counted(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    await _automations(
        hass, _automation("two", [{"delay": {"milliseconds": 300}}, {"action": "test.slow"}])
    )
    await _run(hass, 0.9)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.waiting_seconds >= 0.29
    assert run.own_seconds < 0.1
    assert run.slowest.kind == "test.slow"


async def test_steps_in_parallel_end_within_their_own_branch(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    """The other branch's steps start while this one's command runs; the
    command still ends at the next step of its own branch (rule AUTO-04)."""
    await _automations(
        hass,
        _automation(
            "parallel",
            [
                {
                    "parallel": [
                        {"sequence": [{"action": "test.slow", "data": {"seconds": 0.3}}, {"delay": {"milliseconds": 10}}]},
                        {
                            "sequence": [
                                {"delay": {"milliseconds": 100}},
                                {"action": "test.slow", "data": {"seconds": 0.05}},
                                {"delay": {"milliseconds": 10}},
                            ]
                        },
                    ]
                }
            ],
        ),
    )
    await _run(hass, 1.0)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.slowest.path == "action/0/parallel/0/sequence/0"
    assert 0.28 <= run.slowest.seconds < 0.4
    assert run.slowest.at_most is False


async def test_the_three_slowest_steps_are_kept(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    """The three longest steps, longest first, so a run's time is
    accounted for beyond its single slowest step (rule AUTO-03)."""
    await _automations(
        hass,
        _automation(
            "three_steps",
            [{"action": "test.slow", "data": {"seconds": seconds}} for seconds in (0.1, 0.3, 0.05, 0.2)],
        ),
    )
    await _run(hass, 1.5)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert [step.path for step in run.slowest_steps] == ["action/1", "action/3", "action/0"]
    assert run.slowest is run.slowest_steps[0]


async def test_a_templated_action_is_named_by_what_it_ran(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    """An action named by a template is named by the action the template
    gave when it ran, not by the template's text (rule AUTO-03)."""
    await _automations(hass, _automation("templated", [{"action": "{{ 'test' }}.slow"}]))
    await _run(hass, 1.0)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.slowest.kind == "test.slow"


async def test_a_condition_ends_when_its_branch_begins(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    """A `choose` checks its conditions, then runs its branch: the
    condition ends at the branch's first step, and the branch's wait
    counts as waiting (rules AUTO-03, AUTO-04)."""
    await _automations(
        hass,
        _automation(
            "choose",
            [
                {
                    "choose": [
                        {
                            "conditions": [{"condition": "template", "value_template": "{{ true }}"}],
                            "sequence": [
                                {"delay": {"milliseconds": 500}},
                                {"action": "test.slow", "data": {"seconds": 0.1}},
                            ],
                        }
                    ]
                }
            ],
        ),
    )
    await _run(hass, 1.2)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.slowest.kind == "test.slow"
    assert 0.08 <= run.slowest.seconds < 0.3
    assert 0.45 <= run.waiting_seconds < 0.6
    assert run.own_seconds < 0.3


async def test_the_slowest_step_is_the_longest_even_when_known_only_to_within_its_block(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    """The last step of a branch is known to end only with its block; it
    is still the slowest when it is the longest (rule AUTO-04)."""
    await _automations(
        hass,
        _automation(
            "longest",
            [
                {
                    "parallel": [
                        {"sequence": [{"action": "test.slow", "data": {"seconds": 0.4}}]},
                        {
                            "sequence": [
                                {"action": "test.slow", "data": {"seconds": 0.02}},
                                {"delay": {"milliseconds": 500}},
                            ]
                        },
                    ]
                }
            ],
        ),
    )
    await _run(hass, 1.2)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.slowest.path == "action/0/parallel/0/sequence/0"
    assert run.slowest.at_most is True
    assert 0.38 <= run.slowest.seconds < 0.7


async def test_a_run_slower_than_its_normal_is_not_flagged_for_that_alone(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    await _automations(hass, _automation("three", [{"action": "test.slow"}]))
    watch = loaded_entry.runtime_data.automations
    for _ in range(FEWEST_RUNS_FOR_NORMAL):
        await _run(hass, 0.1)
    await asyncio.sleep(0.5)
    assert watch.runs_today == FEWEST_RUNS_FOR_NORMAL
    slow_service["seconds"] = 0.7
    await _run(hass, 1.3)
    assert watch.stalled_today == 0
    run = watch.slowest_today
    assert run.own_seconds >= 0.7
    assert run.normal_seconds is not None and run.normal_seconds < 0.1


async def test_there_is_no_normal_before_enough_runs(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    await _automations(hass, _automation("four", [{"action": "test.slow"}]))
    await _run(hass, 0.5)
    watch = loaded_entry.runtime_data.automations
    assert watch.runs_today == 1
    assert watch.slowest_today.normal_seconds is None


async def test_a_stall_from_elsewhere_delays_the_run(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    await _automations(hass, _automation("five", [{"action": "test.slow"}]))
    await asyncio.sleep(0.3)
    slow_service["seconds"] = 0.8
    hass.loop.call_later(0.1, _slow_one().hold_the_loop, 0.5)
    await _run(hass, 1.8)
    watch = loaded_entry.runtime_data.automations
    run = watch.slowest_today
    # The stall planted is named. A build machine can stall on its own
    # while the run waits (seen once, 0.45 s, in the test's own task); that
    # one is real and is named as not known, never as an integration.
    assert "slow_one" in run.delayed_by
    assert set(run.delayed_by) <= {"slow_one", "unknown"}, run.delayed_by
    assert run.delaying == []
    assert watch.stalled_today == 1
    state = hass.states.get(STALLED)
    assert state.state == "1"
    assert state.attributes["automation"] == "automation.test_five"
    assert "slow_one" in state.attributes["delayed_by"].split(", ")
    assert state.attributes["delaying"] is None


def test_a_script_that_stalled_while_the_run_waited_to_start_delayed_it() -> None:
    """A live test: runs triggered during another script's stall waited
    1.72 s to start; that stall delayed them, while the script's own run
    caused it (rule AUTO-08)."""
    from custom_components.latency_sentinel.automations import AutomationRun, stalls_during
    from custom_components.latency_sentinel.cause import Cause
    from custom_components.latency_sentinel.loop_watch import Stall

    now = dt_util.utcnow()
    script = Cause("script", "jinja2", ("homeassistant/components/script/entity.py:440 in _service_handler",), 2)
    stall = Stall(now + timedelta(seconds=1.746), 1.63, False, script)
    waited = AutomationRun(
        "automation.burst", "Burst", now + timedelta(seconds=1.7275), 1.724, 0.0, 0.0003, 0.0, 1.725, None
    )
    assert stalls_during([stall], waited) == (["script"], [])
    holder = AutomationRun("script.hold", "Hold", now, None, 0.0, 1.75, 0.0, 1.75, None)
    assert stalls_during([stall], holder) == ([], ["script"])


async def test_a_run_late_in_a_busy_day_is_still_delayed(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    """Past the day's 200th stall a run is still judged against its
    stalls (rule LOOP-07)."""
    from custom_components.latency_sentinel.cause import Cause

    busy = Cause("hue", "aiohue", ("hue/light.py:10 update",), 3)
    for _ in range(250):
        loaded_entry.runtime_data.record_stall(0.2, busy)
    await _automations(hass, _automation("five", [{"action": "test.slow"}]))
    await asyncio.sleep(0.3)
    slow_service["seconds"] = 0.8
    hass.loop.call_later(0.1, _slow_one().hold_the_loop, 0.5)
    await _run(hass, 1.8)
    assert "slow_one" in loaded_entry.runtime_data.automations.slowest_today.delayed_by


async def test_a_stall_in_the_runs_own_step_is_one_it_caused(hass: HomeAssistant, loaded_entry) -> None:
    async def handle(call: ServiceCall) -> None:
        _slow_one().hold_the_loop(0.5)

    hass.services.async_register("slow_one", "hold", handle)
    await _automations(hass, _automation("seven", [{"action": "slow_one.hold"}]))
    await asyncio.sleep(0.3)
    await _run(hass, 1.6)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.delaying == ["slow_one"]
    assert run.delayed_by == []


async def test_a_stall_in_the_integration_behind_the_entity_is_one_it_caused(hass: HomeAssistant, loaded_entry) -> None:
    """A live test: a `switch.turn_on` step on a template switch whose
    turn-on renders a heavy template stalls in Template, not Switch; the
    run caused it (rule AUTO-08)."""
    heavy = (
        "{% set ns = namespace(n=0) %}{% for i in range(1000) %}{% for j in range(1000) %}"
        "{% set ns.n = ns.n + 1 %}{% endfor %}{% endfor %}{{ ns.n }}"
    )
    switch = {"name": "Busy", "unique_id": "busy", "turn_on": [{"variables": {"busy": heavy}}], "turn_off": []}
    assert await async_setup_component(hass, "template", {"template": [{"switch": [switch]}]})
    await hass.async_block_till_done()
    await _automations(hass, _automation("nine", [{"action": "switch.turn_on", "target": {"entity_id": "switch.busy"}}]))
    await asyncio.sleep(0.3)
    await _run(hass, 2.5)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.delaying == ["template"], (run.delaying, run.delayed_by)
    assert run.delayed_by == []


async def test_a_stall_while_the_run_only_waits_is_not_counted(hass: HomeAssistant, loaded_entry) -> None:
    await _automations(hass, _automation("eight", [{"delay": {"milliseconds": 900}}]))
    await asyncio.sleep(0.3)
    hass.loop.call_later(0.2, _slow_one().hold_the_loop, 0.5)
    await _run(hass, 2.0)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.delayed_by == [] and run.delaying == []


async def test_an_automation_with_no_id_is_passed_over(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    await _automations(hass, _automation(None, [{"action": "test.slow"}]))
    await _run(hass)
    assert loaded_entry.runtime_data.automations.runs_today == 0


async def test_runs_are_not_heard_while_monitoring_is_off(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    await _automations(hass, _automation("six", [{"action": "test.slow"}]))
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.latency_sentinel_monitoring"}, blocking=True)
    await _run(hass)
    assert loaded_entry.runtime_data.automations.runs_today == 0
    assert hass.states.get(STALLED).state == "unavailable"


async def test_with_only_stalled_runs_timed_an_untouched_run_is_passed_over(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    watch = loaded_entry.runtime_data.automations
    watch.set_mode(AUTOMATIONS_STALLED_ONLY)
    await _automations(hass, _automation("nine", [{"action": "test.slow"}]))
    slow_service["seconds"] = 0.1
    await _run(hass, 0.7)
    assert watch.runs_today == 0
    assert watch.runs_passed_over == 1


async def test_with_only_stalled_runs_timed_a_run_a_stall_touched_is_read(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    watch = loaded_entry.runtime_data.automations
    watch.set_mode(AUTOMATIONS_STALLED_ONLY)
    await _automations(hass, _automation("ten", [{"action": "test.slow"}]))
    await asyncio.sleep(0.3)
    slow_service["seconds"] = 0.8
    hass.loop.call_later(0.1, _slow_one().hold_the_loop, 0.5)
    await _run(hass, 1.8)
    assert watch.runs_today == 1
    assert watch.runs_passed_over == 0
    assert watch.slowest_today.delayed_by == ["slow_one"]


async def test_paused_no_run_is_heard_and_full_timing_hears_again(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    watch = loaded_entry.runtime_data.automations
    await _automations(hass, _automation("eleven", [{"action": "test.slow"}]))
    watch.set_mode(AUTOMATIONS_PAUSED)
    assert not watch.watching
    await _run(hass)
    assert watch.runs_today == 0 and watch.runs_passed_over == 0
    watch.set_mode(AUTOMATIONS_FULL)
    assert watch.watching
    await _run(hass)
    assert watch.runs_today == 1


async def test_a_paused_timing_stays_paused_when_monitoring_comes_back_on(
    hass: HomeAssistant, loaded_entry
) -> None:
    watch = loaded_entry.runtime_data
    watch.automations.set_mode(AUTOMATIONS_PAUSED)
    watch.stop()
    watch.automations.start()
    assert not watch.automations.watching
    watch.automations.stop()
    watch.automations.set_mode(AUTOMATIONS_FULL)
    assert not watch.automations.watching, "monitoring is off, so nothing listens"


async def test_a_trace_already_let_go_is_counted_never_guessed(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    await _automations(hass, _automation("seven", [{"action": "test.slow"}]))
    watch = loaded_entry.runtime_data.automations
    hass.bus.async_fire("ls_test")
    await hass.async_block_till_done()
    for waiting in watch._waiting.values():
        waiting.trace = None
    hass.data[DATA_TRACE].clear()
    await asyncio.sleep(0.5)
    assert watch.runs_today == 0
    assert watch.runs_let_go == 1


async def test_a_burst_outlasting_the_traces_kept_is_read_whole(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    """Home Assistant keeps an item's last five traces; twelve runs at
    once are all read (rule AUTO-02)."""
    await _automations(hass, _automation("burst", [{"action": "test.slow"}], mode="parallel", max=20))
    watch = loaded_entry.runtime_data.automations
    for _ in range(12):
        hass.bus.async_fire("ls_test")
    await asyncio.sleep(1.2)
    assert (watch.runs_today, watch.runs_let_go) == (12, 0)


async def test_a_queue_longer_than_the_traces_kept_names_every_wait(
    hass: HomeAssistant, loaded_entry, nothing_written, slow_service
) -> None:
    """Each of eight runs in line has the time it waited taken out of its
    own, the ones whose previous run's trace is gone too (rule AUTO-12)."""
    slow_service["seconds"] = 0.1
    await _automations(hass, _automation("line", [{"action": "test.slow"}], mode="queued", max=20))
    watch = loaded_entry.runtime_data.automations
    for _ in range(8):
        hass.bus.async_fire("ls_test")
    await asyncio.sleep(2.2)
    runs = sorted(watch.unwritten, key=lambda run: run.finished)
    assert len(runs) == 8 and watch.runs_let_go == 0
    waits = [run.queued_seconds for run in runs]
    assert waits == sorted(waits) and waits[0] == 0 and waits[-1] > 0.5
    longest = max(run.own_seconds for run in runs)
    assert longest < waits[-1] / 2, [(run.own_seconds, run.queued_seconds) for run in runs]


async def test_a_script_called_again_and_again_by_one_run_is_read_each_time(
    hass: HomeAssistant, loaded_entry, nothing_written, slow_service
) -> None:
    """The calls share the run's context (rule AUTO-09)."""
    assert await async_setup_component(hass, "script", {"script": {"say": {"sequence": [{"action": "test.slow"}]}}})
    await _automations(hass, _automation("thrice", [{"action": "script.say"}] * 3))
    watch = loaded_entry.runtime_data.automations
    await _run(hass, 1.2)
    assert len([run for run in watch.unwritten if run.kind == "script"]) == 3
    (run,) = [run for run in watch.unwritten if run.kind == "automation"]
    assert all(step.inside is not None for step in run.slowest_steps)


@pytest.mark.parametrize("moved", [3600.0, -3600.0])
async def test_a_run_the_clock_was_moved_under_is_not_timed(
    hass: HomeAssistant, loaded_entry, slow_service, monkeypatch, moved: float
) -> None:
    """A clock put right by an hour mid-run would make the run an hour
    long, or none at all: neither is kept (rule AUTO-13)."""
    await _automations(hass, _automation("clock", [{"action": "test.slow"}, {"action": "test.slow"}]))
    watch = loaded_entry.runtime_data.automations
    real = dt_util.utcnow
    hass.bus.async_fire("ls_test")
    await asyncio.sleep(0.05)
    monkeypatch.setattr(dt_util, "utcnow", lambda: real() + timedelta(seconds=moved))
    await asyncio.sleep(1.0)
    assert (watch.runs_today, watch.runs_let_go, watch.runs_clock_moved) == (0, 0, 1)
    assert not watch._waiting


def test_a_clock_only_drifting_is_not_moved(monkeypatch) -> None:
    now = automations.time.monotonic()
    waiting = automations._Waiting("automation", "automation.a", None, "c", "automation.a", "A", dt_util.utcnow(), now - 7200)
    for ahead, moved in ((0.9, False), (-6.0, False), (9.5, True), (-9.5, True)):
        monkeypatch.setattr(automations, "_clock_ahead", lambda ahead=ahead: ahead)
        assert automations._clock_moved(waiting) is moved, ahead


async def test_runs_and_normals_survive_a_restart(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    await _automations(hass, _automation("eight", [{"action": "test.slow"}]))
    for _ in range(FEWEST_RUNS_FOR_NORMAL):
        await _run(hass, 0.1)
    await asyncio.sleep(0.5)
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    assert await hass.config_entries.async_setup(loaded_entry.entry_id)
    await hass.async_block_till_done()
    summary = loaded_entry.runtime_data.automations.summary()
    assert summary["runs_today"] == FEWEST_RUNS_FOR_NORMAL
    assert summary["automations_with_a_normal"] == 1


async def test_midnight_starts_the_count_again(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    await _automations(hass, _automation("nine", [{"action": "test.slow"}]))
    await _run(hass)
    watch = loaded_entry.runtime_data
    assert watch.automations.runs_today == 1
    watch.today_date = dt_util.now().date().replace(year=2000)
    watch._midnight(dt_util.now())
    assert watch.automations.runs_today == 0


async def test_the_diagnostics_list_the_runs(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    await _automations(hass, _automation("ten", [{"action": "test.slow"}]))
    await _run(hass)
    data = await async_get_config_entry_diagnostics(hass, loaded_entry)
    assert data["automations"]["runs_today"] == 1
    assert data["automations"]["slowest_today"]["automation"] == "automation.test_ten"
    assert data["own_cost"]["automation_runs"]["runs_read"] == 1


def test_what_each_step_is_read_from_the_configuration() -> None:
    config = {
        "actions": [
            {"delay": 5},
            {"choose": [{"conditions": [], "sequence": [{"action": "light.turn_on"}, {"wait_template": "x"}]}]},
            {"if": [], "then": [{"service": "switch.turn_off"}]},
            {"repeat": {"count": 2, "sequence": [{"event": "x"}]}},
            {"variables": {"a": 1}},
            {"action": "homeassistant.turn_{{ states('input_boolean.away') }}"},
            {"action": "{% if is_state('sun.sun', 'below_horizon') %}light.turn_on{% endif %}"},
        ]
    }
    assert step_kind(config, "action/0") == "wait"
    assert step_kind(config, "action/1") == "group"
    assert step_kind(config, "action/1/choose/0/sequence/0") == "light.turn_on"
    assert step_kind(config, "action/1/choose/0/sequence/1") == "wait"
    assert step_kind(config, "action/2/then/0") == "switch.turn_off"
    assert step_kind(config, "action/3/repeat/sequence/0") == "step"
    assert step_kind(config, "action/4") == "step"
    assert step_kind(config, "action/9") == "step"
    # Never a template's text: it can hold names and values.
    assert step_kind(config, "action/5") == step_kind(config, "action/6") == "templated action"
    assert step_kind({"action": [{"delay": 1}]}, "action/0") == "wait"


# ------------------------------------------------------------- late timers

def _next_whole_second(after: float):
    """A whole second at least `after` seconds from now, local time."""
    from datetime import timedelta

    moment = dt_util.now() + timedelta(seconds=after)
    return (moment + timedelta(seconds=1)).replace(microsecond=0)


async def _runs_of(loaded_entry, entity_id: str) -> list:
    """The runs of one automation or script in the last hour, those
    written to the database included: on the hour, the runs held are
    written, and a test running across the hour must still find them
    (rule STOR-05)."""
    from datetime import timedelta

    now = dt_util.utcnow()
    runs = await loaded_entry.runtime_data.async_with_period_runs(now - timedelta(hours=1), now, list)
    return [run for run in runs if run.entity_id == entity_id]


async def _late_timer(hass: HomeAssistant, loaded_entry, trigger: dict, second, hold: float):
    """Set an automation for `second`, hold the loop from just before that
    second for `hold` seconds, so the run starts late whatever point into
    the second Home Assistant chose, and return its run once read."""
    await _automations(hass, {"alias": "Test timer", "id": "timer", "triggers": [trigger],
                              "actions": [{"action": "test.slow", "data": {"seconds": 0}}]})
    start_hold = (second - dt_util.now()).total_seconds() - 0.05
    hass.loop.call_later(start_hold, _slow_one().hold_the_loop, hold)
    await asyncio.sleep(start_hold + hold + 0.9)
    await hass.async_block_till_done()
    await hass.services.async_call("automation", "turn_off", {"entity_id": "automation.test_timer"}, blocking=True)
    (run,) = await _runs_of(loaded_entry, "automation.test_timer")
    return run


def _due_exactly(run, timer) -> bool:
    """The run's due moment falls at the point into the second Home
    Assistant chose for its timer."""
    from datetime import timedelta

    due = run.started - timedelta(seconds=run.trigger_seconds)
    return abs(due.microsecond - timer.microsecond) <= 1 or abs(due.microsecond - timer.microsecond) >= 999_999


async def test_a_fixed_time_that_ran_late_is_timed_from_home_assistants_own_timer(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    """Held 0.9 s from just before its second, the run starts 0.35 to 0.8 s
    after the point Home Assistant chose, which is read from its own
    timer: exact, and the stall held it up (rules AUTO-08, AUTO-10)."""
    from custom_components.latency_sentinel.timers import ClockReader

    second = _next_whole_second(1.2)
    trigger = {"trigger": "time", "at": second.strftime("%H:%M:%S")}
    await _automations(hass, {"alias": "Test timer", "id": "timer", "triggers": [trigger], "actions": []})
    (timer,) = ClockReader(hass).timers("automation.test_timer")
    run = await _late_timer(hass, loaded_entry, trigger, second, 0.9)
    assert run.trigger_at_most is False
    assert run.trigger_seconds is not None and 0.3 <= run.trigger_seconds <= 0.9, run.trigger_seconds
    assert _due_exactly(run, timer), (run.started, run.trigger_seconds, timer.microsecond)
    assert run.delayed_by == ["slow_one"]
    assert run.own_seconds >= run.trigger_seconds, "the lateness is part of the run's own time"


async def test_a_time_pattern_that_ran_late_is_timed_from_home_assistants_own_timer(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    from custom_components.latency_sentinel.timers import ClockReader

    second = _next_whole_second(1.2)
    trigger = {"trigger": "time_pattern", "seconds": second.second}
    await _automations(hass, {"alias": "Test timer", "id": "timer", "triggers": [trigger], "actions": []})
    (timer,) = ClockReader(hass).timers("automation.test_timer")
    run = await _late_timer(hass, loaded_entry, trigger, second, 0.9)
    assert run.trigger_at_most is False
    assert run.trigger_seconds is not None and 0.3 <= run.trigger_seconds <= 0.9, run.trigger_seconds
    assert _due_exactly(run, timer)
    assert run.delayed_by == ["slow_one"]


async def test_a_timer_that_cannot_be_read_falls_back_to_at_most_and_says_so(
    hass: HomeAssistant, loaded_entry, slow_service, monkeypatch, caplog
) -> None:
    """With Home Assistant's timer not where it is expected, the run's
    lateness is "at most", from 0.05 s past its second, kept out of its own
    time, and one message asks for it to be reported (rule AUTO-10)."""
    from custom_components.latency_sentinel import timers

    monkeypatch.setattr(timers, "_TIMER", None)
    second = _next_whole_second(1.2)
    run = await _late_timer(hass, loaded_entry, {"trigger": "time", "at": second.strftime("%H:%M:%S")}, second, 0.9)
    assert run.trigger_at_most is True
    assert run.trigger_seconds is not None and 0.75 <= run.trigger_seconds <= 0.95, run.trigger_seconds
    assert run.own_seconds < 0.2, "an \"at most\" lateness may be Home Assistant's own spread"
    warnings = [r for r in caplog.records if "could not read when Home Assistant meant" in r.getMessage()]
    assert len(warnings) == 1 and "/issues" in warnings[0].getMessage()
    assert run.as_dict()["stages"]["trigger_to_start_at_most"] is True


async def test_a_trigger_that_waits_is_timed_from_the_end_of_its_wait(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    """A state held `for:` 0.4 s, with the loop held from 0.3 s to 0.9 s:
    due at 0.4 s, started about 0.5 s late."""
    hass.states.async_set("input_boolean.ls_door", "off")
    await _automations(hass, {"alias": "Test timer", "id": "timer",
                              "triggers": [{"trigger": "state", "entity_id": "input_boolean.ls_door", "to": "on",
                                            "for": {"milliseconds": 400}}],
                              "actions": [{"action": "test.slow", "data": {"seconds": 0}}]})
    hass.states.async_set("input_boolean.ls_door", "on")
    hass.loop.call_later(0.3, _slow_one().hold_the_loop, 0.6)
    await asyncio.sleep(1.8)
    await hass.async_block_till_done()
    (run,) = await _runs_of(loaded_entry, "automation.test_timer")
    assert run.trigger_seconds is not None and 0.4 <= run.trigger_seconds <= 0.65, run.trigger_seconds
    assert run.trigger_at_most is False
    assert run.waiting_seconds == 0, "the wait before the run is the trigger's, not the run's"


def test_a_time_patterns_due_second() -> None:
    """The latest whole second at or before the moment it ran that the
    pattern matches; none past a minute back, or with no pattern (rule
    AUTO-10)."""
    from datetime import datetime

    fired = dt_util.as_local(datetime(2026, 12, 9, 12, 0, 4, 300000, tzinfo=dt_util.UTC))
    assert automations._pattern_due(fired, {"seconds": "/5"}) == fired.replace(second=0, microsecond=0)
    assert automations._pattern_due(fired, {"minutes": "/30"}) == fired.replace(second=0, microsecond=0)
    assert automations._pattern_due(fired, {"seconds": 30}) == fired.replace(second=30, microsecond=0) - timedelta(minutes=1)
    assert automations._pattern_due(fired, {"hours": (fired.hour + 1) % 24}) is None, "more than a minute back"
    assert automations._pattern_due(fired, {}) is None
    assert automations._pattern_due(fired, {"seconds": "/x"}) is None


async def test_at_most_is_kept_in_the_file(hass: HomeAssistant, loaded_entry) -> None:
    """Written and read back, a trigger to start known only as "at most"
    stays so (rules AUTO-10, STOR-10)."""
    from datetime import timedelta

    from custom_components.latency_sentinel.automations import AutomationRun

    watch = loaded_entry.runtime_data
    now = dt_util.utcnow()
    run = AutomationRun("automation.morning", "Morning", now - timedelta(seconds=5), 0.4, 0.0, 0.1, 0.0, 0.1, None,
                        trigger_at_most=True)
    exact = AutomationRun("automation.evening", "Evening", now - timedelta(seconds=4), 0.2, 0.0, 0.1, 0.0, 0.3, None)
    watch.automations.unwritten.extend([run, exact])
    await watch.async_write()
    read = await watch.async_with_period_runs(now - timedelta(minutes=1), now, list)
    assert {r.name: r.trigger_at_most for r in read} == {"Morning": True, "Evening": False}



# --------------------------------------------- what held a run, and why

async def test_a_held_run_names_its_trigger_the_stall_its_step_and_how_long(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    """A run another integration's stall held: what set it off, as Home
    Assistant says it, and for the stall, whose it was, how long it held
    the run, at which step, and that the run did not cause it (rule
    AUTO-11)."""
    await _automations(hass, _automation("five", [{"action": "test.slow"}]))
    await asyncio.sleep(0.3)
    slow_service["seconds"] = 0.8
    hass.loop.call_later(0.1, _slow_one().hold_the_loop, 0.5)
    await _run(hass, 1.8)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.trigger == "event 'ls_test'"
    (held,) = [entry for entry in run.held if entry["by"] == "slow_one"]
    print(f"held: {held}")
    assert 0.4 <= held["seconds"] <= 0.65
    assert held["step"] == "action/0 test.slow"
    assert held["caused"] is False
    assert run.as_dict()["trigger"] == "event 'ls_test'" and run.as_dict()["held"] == run.held


async def test_a_run_whose_own_step_rendered_a_template_says_so(hass: HomeAssistant, loaded_entry) -> None:
    """A template switch whose turn-on renders a heavy template: the run
    caused the stall, at its step, while rendering a template (rules
    AUTO-11, CAUSE-10)."""
    heavy = (
        "{% set ns = namespace(n=0) %}{% for i in range(1000) %}{% for j in range(1000) %}"
        "{% set ns.n = ns.n + 1 %}{% endfor %}{% endfor %}{{ ns.n }}"
    )
    switch = {"name": "Busy", "unique_id": "busy", "turn_on": [{"variables": {"busy": heavy}}], "turn_off": []}
    assert await async_setup_component(hass, "template", {"template": [{"switch": [switch]}]})
    await hass.async_block_till_done()
    await _automations(hass, _automation("nine", [{"action": "switch.turn_on", "target": {"entity_id": "switch.busy"}}]))
    await asyncio.sleep(0.3)
    await _run(hass, 2.5)
    run = loaded_entry.runtime_data.automations.slowest_today
    (held,) = [entry for entry in run.held if entry["by"] == "template"]
    print(f"held: {held}")
    assert held["caused"] is True
    assert held["why"] == "rendering a template"
    assert held["step"] == "action/0 switch.turn_on"
    assert held["working_on"] == "entity:switch.busy"


async def test_a_motion_trigger_is_kept_as_home_assistant_says_it(hass: HomeAssistant, loaded_entry, nothing_written) -> None:
    hass.states.async_set("binary_sensor.hall_motion", "off")
    config = {"id": "motion", "alias": "Hall motion light",
              "triggers": [{"trigger": "state", "entity_id": "binary_sensor.hall_motion", "to": "on"}],
              "actions": [{"delay": 0}]}
    await _automations(hass, config)
    await asyncio.sleep(0.3)
    hass.states.async_set("binary_sensor.hall_motion", "on")
    await asyncio.sleep(0.8)
    await hass.async_block_till_done()
    (run,) = [r for r in loaded_entry.runtime_data.automations.unwritten if r.entity_id == "automation.hall_motion_light"]
    assert run.trigger == "state of binary_sensor.hall_motion"
    assert automations.someone_waiting(run.trigger)


@pytest.mark.parametrize(
    ("source", "waiting"),
    [
        ("state of binary_sensor.hall_motion", True), ("state of light.porch", True),
        ("state of switch.kettle", True), ("event 'zha_event'", True), ("mqtt topic zigbee2mqtt/button", True),
        ("Tag scanned", True), ("state of sensor.outdoor_temperature", False),
        ("numeric state of sensor.humidity", False), ("time pattern", False), ("time", False),
        ("Home Assistant starting", False), ("", False),
    ],
)
def test_who_may_be_waiting_on_a_run(source: str, waiting: bool) -> None:
    """Set off by a person or a device, someone may be waiting; by a
    clock, a reading or a start, no one is (rule AUTO-11)."""
    assert automations.someone_waiting(source) is waiting


async def test_what_held_a_run_is_kept_in_the_file(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    import sqlite3

    from custom_components.latency_sentinel.database import FILE, FOLDER

    await _automations(hass, _automation("five", [{"action": "test.slow"}]))
    await asyncio.sleep(0.3)
    slow_service["seconds"] = 0.8
    hass.loop.call_later(0.1, _slow_one().hold_the_loop, 0.5)
    await _run(hass, 1.8)
    await loaded_entry.runtime_data.async_write()
    with sqlite3.connect(hass.config.path(FOLDER, FILE)) as connection:
        ((source, held),) = connection.execute(
            "SELECT trigger_source, held FROM automation_runs WHERE entity_id = 'automation.test_five'"
        ).fetchall()
    assert source == "event 'ls_test'"
    assert any(entry["by"] == "slow_one" and entry["step"] == "action/0 test.slow" for entry in json.loads(held))
    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    back = loaded_entry.runtime_data.automations.slowest_today
    assert back.entity_id == "automation.test_five"
    assert back.trigger == "event 'ls_test'" and back.held, "read back after a restart"


def test_a_hold_too_short_to_notice_is_not_named() -> None:
    """A stall that held a run under 0.01 s is left out; one that held it
    longer is named (rule AUTO-11)."""
    from custom_components.latency_sentinel.automations import AutomationRun, held_during
    from custom_components.latency_sentinel.cause import Cause
    from custom_components.latency_sentinel.loop_watch import Stall

    started = dt_util.utcnow() - timedelta(seconds=5)
    run = AutomationRun("automation.lights", "Lights", started, 0.0, 0.0, 1.0, 0.0, 1.0, None)
    feed = Cause("usgs_earthquakes_feed", "geojson", ("site-packages/geojson/base.py:68 in to_instance",), 1)
    brushed = Stall(started + timedelta(seconds=0.001), 0.4, False, feed)
    held = Stall(started + timedelta(seconds=0.5), 0.05, False, feed)
    assert [entry["seconds"] for entry in held_during([brushed], run)] == []
    assert [entry["seconds"] for entry in held_during([brushed, held], run)] == [0.05]


async def test_speaking_is_waited_for_and_left_out_of_a_runs_own_time(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    """An announcement spoken by text-to-speech or a voice assistant is
    waited for, as a delay is: left out of the run's own time (rule
    AUTO-04)."""
    from custom_components.latency_sentinel.automations import speaks

    async def speak(call: ServiceCall) -> None:
        await asyncio.sleep(0.3)

    hass.services.async_register("tts", "speak", speak)
    await _automations(hass, _automation("speaking", [{"action": "tts.speak"}, {"action": "test.slow"}]))
    slow_service["seconds"] = 0.05
    await _run(hass, 1.0)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.waiting_seconds >= 0.29, run
    assert run.own_seconds < 0.25, run
    assert [step.kind for step in run.slowest_steps][:1] == ["tts.speak"], "still listed among its steps"
    assert speaks("tts.cloud_say") and speaks("assist_satellite.announce") and speaks("assist_satellite.start_conversation")
    assert not speaks("light.turn_on") and not speaks("notify.mobile_app_phone") and not speaks("media_player.play_media")


SAYS = {"action": "assist_satellite.announce"}


@pytest.mark.parametrize(
    "actions",
    [
        pytest.param([{"parallel": [SAYS, SAYS]}], id="parallel, a step on its own"),
        pytest.param([{"parallel": SAYS}], id="parallel, no list"),
        pytest.param([{"parallel": [{"sequence": [SAYS]}, {"sequence": SAYS}]}], id="parallel, a sequence"),
        pytest.param([{"parallel": [{"if": "{{ true }}", "then": [SAYS]}] * 2}], id="parallel, an if"),
        pytest.param([{"parallel": [{"delay": {"milliseconds": 300}}] * 2}], id="parallel, a delay"),
        pytest.param([{"if": "{{ true }}", "then": SAYS}], id="then, no list"),
        pytest.param([{"if": "{{ false }}", "then": [], "else": SAYS}], id="else, no list"),
        pytest.param([{"choose": {"conditions": "{{ true }}", "sequence": SAYS}}], id="choose, no list"),
        pytest.param([{"choose": [], "default": SAYS}], id="default, no list"),
        pytest.param([{"repeat": {"count": 1, "sequence": SAYS}}], id="repeat, no list"),
        pytest.param([{"sequence": SAYS}], id="sequence, no list"),
        pytest.param(SAYS, id="actions, no list"),
    ],
)
async def test_waiting_is_left_out_however_the_step_is_written(
    hass: HomeAssistant, loaded_entry, slow_service, actions
) -> None:
    """Home Assistant's trace counts the list and the sequence it puts
    around a step written without them; the step is found all the same
    (rule AUTO-04)."""

    async def speak(call: ServiceCall) -> None:
        await asyncio.sleep(0.3)

    hass.services.async_register("assist_satellite", "announce", speak)
    await _automations(hass, _automation("shapes", actions))
    await _run(hass, 1.0)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.waiting_seconds >= 0.29, run
    assert run.own_seconds < 0.2, run


async def test_a_script_that_speaks_side_by_side_does_not_slow_its_automation(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    """A voice announcement script as houses write it: two speakers in
    a `parallel`, each in an `if`. Seven seconds of speaking counted as
    the automation's own time (rules AUTO-04, AUTO-09)."""

    async def speak(call: ServiceCall) -> None:
        await asyncio.sleep(0.3)

    hass.services.async_register("assist_satellite", "announce", speak)
    speaker = {"if": "{{ true }}", "then": [SAYS]}
    assert await async_setup_component(
        hass, "script", {"script": {"say": {"mode": "queued", "sequence": [{"parallel": [speaker, speaker]}]}}}
    )
    await _automations(
        hass, _automation("door_ajar", [{"action": "script.say"}, {"action": "test.slow", "data": {"seconds": 0.05}}])
    )
    await _run(hass, 1.2)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.entity_id == "automation.test_door_ajar"
    assert run.waiting_seconds >= 0.29, run
    assert 0.04 <= run.own_seconds < 0.2, "the work beside the speaking is still counted"


async def test_a_branch_that_stops_at_its_condition_is_not_at_work(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    """Two speakers side by side, and only one is to speak: the trace
    does not say when the other's branch ended, and it must not count as
    work for as long as the first one speaks (rule AUTO-04)."""

    async def speak(call: ServiceCall) -> None:
        await asyncio.sleep(0.4)

    hass.services.async_register("assist_satellite", "announce", speak)

    def speaker(wanted: str, last: str) -> dict:
        return {
            "if": [{"condition": "template", "value_template": wanted}, {"condition": "template", "value_template": last}],
            "then": [SAYS],
        }

    assert await async_setup_component(
        hass, "script", {"script": {"say": {"mode": "queued", "sequence": [
            {"condition": "template", "value_template": "{{ true }}"},
            {"parallel": [speaker("{{ true }}", "{{ true }}"), speaker("{{ true }}", "{{ false }}")]},
        ]}}}
    )
    await _automations(hass, _automation("door_ajar", [{"action": "script.say"}]))
    await _run(hass, 1.2)
    watch = loaded_entry.runtime_data.automations
    for run in (watch.slowest_today, *watch.unwritten):
        assert run.waiting_seconds >= 0.39, run
        assert run.own_seconds < 0.2, run
        assert not [step for step in run.slowest_steps if step.kind == "condition" and step.seconds > 0.1]


@pytest.mark.parametrize("template_if", [True, False], ids=["an if as a template", "an if as conditions"])
async def test_only_one_of_two_branches_speaks(hass: HomeAssistant, loaded_entry, slow_service, template_if) -> None:
    async def speak(call: ServiceCall) -> None:
        await asyncio.sleep(0.3)

    hass.services.async_register("assist_satellite", "announce", speak)

    def branch(wanted: str) -> dict:
        return {"if": wanted if template_if else [{"condition": "template", "value_template": wanted}], "then": [SAYS]}

    await _automations(hass, _automation("one_speaks", [{"parallel": [branch("{{ true }}"), branch("{{ false }}")]}]))
    await _run(hass, 1.0)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.waiting_seconds >= 0.29 and run.own_seconds < 0.2, run


async def test_a_quick_action_beside_an_announcement_is_not_slow(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    """The trace says only that a branch's last step ended by the end of
    the block, so it does not turn the speaking beside it into work; work
    after the block still counts (rule AUTO-04)."""

    async def speak(call: ServiceCall) -> None:
        await asyncio.sleep(0.4)

    hass.services.async_register("assist_satellite", "announce", speak)
    await _automations(hass, _automation("flash_and_say", [
        {"parallel": [{"action": "test.slow", "data": {"seconds": 0.01}}, SAYS]},
        {"action": "test.slow", "data": {"seconds": 0.1}},
    ]))
    await _run(hass, 1.2)
    run = loaded_entry.runtime_data.automations.slowest_today
    assert run.waiting_seconds >= 0.39, run
    assert 0.09 <= run.own_seconds < 0.3, run


async def _twice(hass: HomeAssistant, wait: float) -> None:
    hass.bus.async_fire("ls_test")
    await asyncio.sleep(0.05)
    await _run(hass, wait)


async def test_a_queued_run_says_it_waited_for_its_previous_run(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    """A second run of a queued automation waits in line while the first
    one's delay runs. The trace has no step for it; it is not the run's
    own time, and it is said (rule AUTO-12)."""
    await _automations(
        hass, _automation("in_line", [{"action": "test.slow", "data": {"seconds": 0.05}}, {"delay": {"milliseconds": 700}}],
                          mode="queued", max=5)
    )
    await _twice(hass, 2.6)
    first, second = sorted(loaded_entry.runtime_data.automations.unwritten, key=lambda run: run.started)
    assert first.queued_seconds == 0 and not first.queued
    assert 0.6 <= second.queued_seconds < 0.85 and second.queued, second
    assert second.own_seconds < 0.25, second
    assert second.slowest.kind == "queued"
    stages = second.as_dict()["stages"]
    assert 0.69 <= stages["waiting_on_purpose"] < 0.85
    assert stages["waiting_for_its_previous_run"] == round(second.queued_seconds, 4)


async def test_a_queued_run_held_by_a_stall_did_not_wait_in_line(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    """With no run before it, time before a queued run's first step is
    the run's own (rule AUTO-12)."""
    await _automations(hass, _automation("alone", [{"action": "test.slow"}], mode="queued", max=5))
    await _run(hass, 0.7)
    await _run(hass, 0.7)
    for run in loaded_entry.runtime_data.automations.unwritten:
        assert run.queued_seconds == 0


@pytest.mark.parametrize("mode", ["parallel", "restart", "single"])
async def test_only_a_queued_run_waits_in_line(hass: HomeAssistant, loaded_entry, slow_service, mode) -> None:
    await _automations(hass, _automation("not_queued", [{"delay": {"milliseconds": 300}}, {"action": "test.slow"}], mode=mode))
    await _twice(hass, 1.4)
    assert loaded_entry.runtime_data.automations.unwritten
    for run in loaded_entry.runtime_data.automations.unwritten:
        assert run.queued_seconds == 0


async def test_a_command_counted_after_its_run_was_written_keeps_its_sender(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    """The write that empties the waiting line may land between a run
    being read and its command being counted (rule LOOP-16)."""
    await _automations(hass, _automation("sender", [{"action": "test.slow", "data": {"seconds": 0.1}}]))
    await _run(hass, 1.0)
    watch = loaded_entry.runtime_data.automations
    run = watch.unwritten[-1]
    sent = run.started + timedelta(seconds=0.05)
    watch.unwritten.clear()
    assert watch.started_by(run.context_id, sent) == "automation.test_sender"
    assert watch.source_of(run.context_id, "automation.test_sender") == run.trigger != ""


def test_a_stall_that_only_touched_a_run_did_not_hold_it_up() -> None:
    """A stall that shared less than a hundredth of a second with a run
    held it up by nothing anyone could measure, so the run is not one
    held up (rules AUTO-08, AUTO-11)."""
    from custom_components.latency_sentinel.automations import AutomationRun, held_during, stalls_during
    from custom_components.latency_sentinel.cause import Cause
    from custom_components.latency_sentinel.loop_watch import Stall

    now = dt_util.utcnow()
    cause = Cause("hue", "aiohue", ("hue/light.py:12 update",), 2)
    run = AutomationRun("automation.closet", "Closet", now, 0.001, 0.0, 0.006, 0.0, 0.007, None)
    touching = Stall(now + timedelta(seconds=0.002), 0.62, False, cause)
    assert stalls_during([touching], run) == ([], []) and held_during([touching], run) == []
    late = AutomationRun("automation.closet", "Closet", now, 0.3, 0.0, 0.006, 0.0, 0.306, None)
    assert stalls_during([touching], late) == (["hue"], []) and len(held_during([touching], late)) == 1


def test_a_condition_looked_at_is_called_one() -> None:
    from custom_components.latency_sentinel.automations import step_kind

    config = {"actions": [{"choose": [{"conditions": [{"condition": "state"}], "sequence": [{"delay": 1}]}]}]}
    assert step_kind(config, "action/0/choose/0/conditions/0") == "condition"
    assert step_kind(config, "action/1/if/condition/0") == "condition"
    assert step_kind(config, "condition/0") == "condition"
    assert step_kind(config, "action/0/choose/0/sequence/0") == "wait"
