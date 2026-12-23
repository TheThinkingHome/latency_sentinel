# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_budget.py, Version: 0.0.9 (2026-12-22)

"""The budget: the cost measured over 15 minutes, the ladder the
checklist orders, stepping down and back, what each step changes, and
what is recorded and shown (rules BUD-01 to BUD-08).

The clock the budget reads and Latency Sentinel's own processor time are
both stood in for, so an hour runs in a moment; the watchdog's look and
the automation timing each step sets are the real ones."""

from __future__ import annotations

import asyncio

import pytest
from homeassistant.core import HomeAssistant

from custom_components.latency_sentinel.budget import (
    HAPPENED_STARTED,
    MEASURE_SECONDS,
    Budget,
    WATCHING_EVERY_LOOK,
    WATCHING_QUIETER,
    Rung,
    ladder,
)
from custom_components.latency_sentinel.const import (
    AUTOMATIONS_FULL,
    AUTOMATIONS_PAUSED,
    AUTOMATIONS_STALLED_ONLY,
    DEFAULT_FULL_DETAIL,
)
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics
from custom_components.latency_sentinel.watchdog import LOOK_SECONDS, QUIET_EVERY_LOOKS

from .test_harness_timing import block_the_loop

OWN = "sensor.latency_sentinel_own_processor_time_per_hour"
OVER = 30.0  # seconds an hour: 150 percent of the default budget
BETWEEN = 16.0  # 80 percent
UNDER = 10.0  # 50 percent


class _Clock:
    """The budget's clock and Latency Sentinel's processor time, moved on
    by hand a minute at a time."""

    def __init__(self, watch) -> None:
        self.now = 1000.0
        self.used = 0.0
        watch.own_processor_seconds = lambda: self.used

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def budget(loaded_entry):
    """The loaded entry's budget at 20 seconds an hour, on a stand-in
    clock."""
    watch = loaded_entry.runtime_data
    watch.budget.stop()
    clock = _Clock(watch)
    watch.budget = Budget(watch, 20, DEFAULT_FULL_DETAIL, clock=clock)
    watch.budget.start()
    watch.budget.clock = clock
    return watch.budget


def _minutes(budget: Budget, minutes: int, per_hour: float) -> None:
    for _ in range(minutes):
        budget.clock.now += 60
        budget.clock.used += per_hour / 60
        budget._note()


# ------------------------------------------------------------ the ladder


def test_by_default_automation_timing_gives_way_before_stalls() -> None:
    assert ladder(["stalls", "automations"]) == [
        Rung("watching", WATCHING_QUIETER),
        Rung("outline", "sampled"),
        Rung("outline", "off"),
        Rung("automations", AUTOMATIONS_STALLED_ONLY),
        Rung("automations", AUTOMATIONS_PAUSED),
        Rung("stalls", 0.15),
        Rung("stalls", 0.2),
    ]


def test_a_kind_not_ticked_gives_way_first() -> None:
    assert [rung.kind for rung in ladder(["automations"])] == [
        "watching", "outline", "outline", "stalls", "stalls", "automations", "automations"]
    assert [rung.kind for rung in ladder(["stalls"])] == [
        "watching", "automations", "automations", "outline", "outline", "stalls", "stalls"]


def test_the_outline_unticked_gives_way_after_the_quieter_watching_and_before_any_detection() -> None:
    """Left unticked, as it starts, the outline steps to sampled, then to
    none, right after the first step; with the outline switched off, it
    has no steps at all (rules BUD-03, BUD-11, CFG-07)."""
    assert ladder(["automations", "stalls"])[1:3] == [Rung("outline", "sampled"), Rung("outline", "off")]
    assert [rung.kind for rung in ladder([], outline=False)] == [
        "watching", "automations", "automations", "stalls", "stalls"]


def test_the_quieter_watching_is_always_the_first_step() -> None:
    """Before any detection gives way, the recorder and the worker
    threads are looked at once a second while nothing waits (rule
    BUD-09)."""
    for ticked in ([], ["stalls"], ["automations"], ["stalls", "automations"]):
        assert ladder(ticked)[0] == Rung("watching", WATCHING_QUIETER)
        assert [rung.kind for rung in ladder(ticked)].count("watching") == 1


def test_with_nothing_ticked_the_built_in_order_holds() -> None:
    assert ladder([]) == ladder(["stalls", "automations", "outline"])


def test_the_outline_ticked_keeps_its_timing_until_the_unticked_have_given_way() -> None:
    """Ticked with the rest, the outline gives way after automation
    timing and before stalls; ticked alone, after both (rules BUD-03,
    BUD-11)."""
    assert [rung.kind for rung in ladder(["stalls", "automations", "outline"])] == [
        "watching", "automations", "automations", "outline", "outline", "stalls", "stalls"]
    assert [rung.kind for rung in ladder(["outline"])] == [
        "watching", "automations", "automations", "stalls", "stalls", "outline", "outline"]


def test_stall_watching_is_never_stopped_nor_looked_at_finer_than_a_tenth() -> None:
    looks = [rung.setting for rung in ladder([]) if rung.kind == "stalls"]
    assert looks == [0.15, 0.2]
    assert min(looks) > LOOK_SECONDS == 0.1


# ------------------------------------------------------ stepping down


async def test_nothing_steps_before_fifteen_minutes_are_measured(hass: HomeAssistant, budget) -> None:
    _minutes(budget, 14, 1000.0)
    assert budget.level == 0
    assert budget.used_percent > 100
    _minutes(budget, 1, 1000.0)
    assert budget.level == 1


async def test_over_the_budget_it_steps_down_once_each_fifteen_minutes(hass: HomeAssistant, budget) -> None:
    watch = budget.watch
    _minutes(budget, 15, OVER)
    assert budget.level == 1
    assert watch.watchdog.quieter
    assert budget.watching == WATCHING_QUIETER
    assert watch.automations.mode == AUTOMATIONS_FULL
    assert watch.watchdog.look == LOOK_SECONDS
    _minutes(budget, 14, OVER)
    assert budget.level == 1, "held while the measure catches up"
    _minutes(budget, 1, OVER)
    assert budget.level == 2
    assert budget.outline == "sampled"
    assert watch.watchdog.sampling
    assert not watch.steps.installed
    _minutes(budget, 15, OVER)
    assert budget.level == 3
    assert budget.outline == "off"
    assert not watch.watchdog.sampling
    assert not watch.steps.installed
    _minutes(budget, 15, OVER)
    assert budget.level == 4
    assert watch.automations.mode == AUTOMATIONS_STALLED_ONLY
    assert watch.automations.watching
    _minutes(budget, 15, OVER)
    assert budget.level == 5
    assert watch.automations.mode == AUTOMATIONS_PAUSED
    assert not watch.automations.watching
    _minutes(budget, 15, OVER)
    assert budget.level == 6
    assert watch.watchdog.look == 0.15
    _minutes(budget, 15, OVER)
    assert budget.level == 7
    assert watch.watchdog.look == 0.2
    assert watch.watchdog.quieter, "kept on every later step"
    assert [step.happened for step in budget.steps_today] == ["down"] * 7
    assert [step.level for step in budget.steps_today] == [1, 2, 3, 4, 5, 6, 7]
    assert [step.watching for step in budget.steps_today] == [WATCHING_QUIETER] * 7
    assert [step.outline for step in budget.steps_today] == ["timed", "sampled"] + ["off"] * 5


async def test_between_seventy_and_a_hundred_percent_it_stays(hass: HomeAssistant, budget) -> None:
    _minutes(budget, 15, OVER)
    assert budget.level == 1
    _minutes(budget, 180, BETWEEN)
    assert budget.level == 1
    assert 70 <= budget.used_percent <= 100


async def test_at_the_last_step_still_over_is_recorded_once_each_fifteen_minutes(
    hass: HomeAssistant, budget
) -> None:
    _minutes(budget, 105, OVER)
    assert budget.level == 7
    _minutes(budget, 15, OVER)
    _minutes(budget, 14, OVER)
    over = [step for step in budget.steps_today if step.happened == "over at the last step"]
    assert len(over) == 1
    _minutes(budget, 1, OVER)
    over = [step for step in budget.steps_today if step.happened == "over at the last step"]
    assert len(over) == 2
    assert budget.level == 7


# ------------------------------------------------------ stepping back


async def test_under_seventy_percent_for_an_hour_it_steps_back(hass: HomeAssistant, budget) -> None:
    watch = budget.watch
    _minutes(budget, 105, OVER)
    assert budget.level == 7
    # With nothing used, the 15-minute measure is under 70 percent from
    # the 9th quiet minute. A cost that lands the measure on exactly 70
    # percent would leave the minute to rounding.
    _minutes(budget, 68, 0.0)
    assert budget.level == 7
    _minutes(budget, 1, 0.0)
    assert budget.level == 6
    assert watch.watchdog.look == 0.15
    _minutes(budget, 59, UNDER)
    assert budget.level == 6, "held an hour after each step back"
    _minutes(budget, 1, UNDER)
    assert budget.level == 5
    _minutes(budget, 180, UNDER)
    assert budget.level == 2
    assert watch.watchdog.sampling
    _minutes(budget, 60, UNDER)
    assert budget.level == 1
    assert watch.steps.installed
    assert not watch.watchdog.sampling
    assert watch.automations.mode == AUTOMATIONS_FULL
    assert watch.watchdog.quieter, "the first step is the last given back"
    _minutes(budget, 60, UNDER)
    assert budget.level == 0
    assert watch.watchdog.look == LOOK_SECONDS
    assert watch.watchdog.look_seconds is None
    assert not watch.watchdog.quieter
    assert watch.automations.watching
    assert [step.happened for step in budget.steps_today[-7:]] == ["up"] * 7
    assert budget.steps_today[-1].watching == WATCHING_EVERY_LOOK


async def test_switching_monitoring_off_and_on_measures_again(hass: HomeAssistant, budget) -> None:
    watch = budget.watch
    _minutes(budget, 15, OVER)
    assert budget.level == 1
    watch.stop()
    assert budget.measured_per_hour is None
    watch.start()
    _minutes(budget, 14, OVER)
    assert budget.level == 1
    _minutes(budget, 1, OVER)
    assert budget.level == 2
    # The step taken before stays: the quieter watching is still on.
    assert watch.watchdog.quieter
    assert watch.watchdog.sampling
    assert not watch.steps.installed


# ------------------------------------------------------ the real effects


async def test_a_coarser_look_looks_less_often(hass: HomeAssistant, loaded_entry) -> None:
    watchdog = loaded_entry.runtime_data.watchdog
    await asyncio.sleep(0.3)
    before = watchdog.looks
    await asyncio.sleep(1.0)
    fine = watchdog.looks - before
    watchdog.look_seconds = 0.2
    await asyncio.sleep(0.3)
    before = watchdog.looks
    await asyncio.sleep(1.0)
    coarse = watchdog.looks - before
    print(f"looks in one second: {fine} at 0.1 s, {coarse} at 0.2 s")
    assert 8 <= fine <= 11
    assert 4 <= coarse <= 6


class _Counted:
    """Counts the looks taken at a watch, and passes each one on."""

    def __init__(self, watch) -> None:
        self.watch = watch
        self.looks = 0

    def __getattr__(self, name):
        return getattr(self.watch, name)

    def look(self, *args, **kwargs):
        self.looks += 1
        return self.watch.look(*args, **kwargs)


async def _looks_in(seconds: float, *counted: _Counted) -> list[int]:
    before = [c.looks for c in counted]
    await asyncio.sleep(seconds)
    return [c.looks - b for c, b in zip(counted, before, strict=True)]


async def test_the_quieter_watching_looks_once_a_second_while_nothing_waits(
    hass: HomeAssistant, loaded_entry
) -> None:
    """On the budget's first step the recorder and the worker threads
    are looked at once a second while nothing waits, and at every look
    again as soon as something does (rule BUD-09)."""
    from .test_recorder_behind import _Marker, _Recorder
    from .test_workers_busy import _full, _Pool

    from custom_components.latency_sentinel.recorder_watch import RecorderWatch
    from custom_components.latency_sentinel.workers import WorkerWatch

    watchdog = loaded_entry.runtime_data.watchdog
    stand_in, pool = _Recorder(), _Pool()
    recorder = _Counted(RecorderWatch(stand_in, _Marker))
    workers = _Counted(WorkerWatch(pool))
    watchdog.recorder, watchdog.workers = recorder, workers
    await asyncio.sleep(0.3)
    every = await _looks_in(2.0, recorder, workers)
    watchdog.quieter = True
    await asyncio.sleep(0.3)
    quieter = await _looks_in(2.0, recorder, workers)
    stand_in.backlog = 50
    _full(pool, 5)
    await asyncio.sleep(1.2)
    waiting = await _looks_in(1.0, recorder, workers)
    stand_in.backlog = 0
    pool._work_queue.waiting = 0
    print(f"looks in 2 s: every {every}, quieter {quieter}; in 1 s while waiting {waiting}")
    assert all(16 <= n <= 22 for n in every)
    assert all(1 <= n <= 3 for n in quieter)
    assert all(8 <= n <= 11 for n in waiting)
    assert QUIET_EVERY_LOOKS * LOOK_SECONDS == pytest.approx(1.0)


@pytest.mark.parametrize("look", [None, 0.2])
async def test_each_stall_keeps_the_look_it_was_seen_at(hass: HomeAssistant, loaded_entry, look) -> None:
    watch = loaded_entry.runtime_data
    watch.watchdog.look_seconds = look
    await asyncio.sleep(0.5)
    block_the_loop(1.0)
    await asyncio.sleep(0.6)
    (stall,) = watch.today_stalls
    seen_at = look or LOOK_SECONDS
    print(f"look {seen_at} s: planted 1.000 s, recorded {stall.seconds:.4f} s")
    assert stall.look_seconds == seen_at
    assert abs(stall.seconds - 1.0) <= seen_at + 0.05


# ------------------------------------------------------ what is shown


async def test_the_own_cost_sensor_shows_the_budget(hass: HomeAssistant, loaded_entry) -> None:
    attributes = hass.states.get(OWN).attributes
    assert attributes["budget_seconds_per_hour"] == 20
    assert attributes["look_seconds"] == LOOK_SECONDS
    assert attributes["automation_timing"] == AUTOMATIONS_FULL
    assert "budget_used_percent" in attributes


async def test_the_diagnostics_show_the_ladder_and_todays_steps(hass: HomeAssistant, loaded_entry, budget) -> None:
    _minutes(budget, 15, OVER)
    data = await async_get_config_entry_diagnostics(hass, loaded_entry)
    shown = data["budget"]
    assert shown["budget_seconds_per_hour"] == 20
    assert shown["level"] == 1
    assert shown["ladder"][0] == f"watching: {WATCHING_QUIETER}"
    assert shown["ladder"][1] == "outline: sampled"
    assert shown["ladder"][3] == f"automations: {AUTOMATIONS_STALLED_ONLY}"
    assert shown["outline"] == "timed"
    assert shown["watching"] == WATCHING_QUIETER
    assert shown["automation_timing"] == AUTOMATIONS_FULL
    assert shown["budget_used_percent"] == pytest.approx(150, abs=1)
    (step,) = shown["steps_today"]
    assert step["happened"] == "down"
    assert step["watching"] == WATCHING_QUIETER
    assert data["automations"]["timing"] == AUTOMATIONS_FULL


async def test_each_step_is_written_to_the_database(hass: HomeAssistant, loaded_entry, budget) -> None:
    import sqlite3
    from pathlib import Path

    from custom_components.latency_sentinel.database import FILE, FOLDER

    _minutes(budget, 30, OVER)
    await loaded_entry.runtime_data.async_write()
    with sqlite3.connect(Path(hass.config.path(FOLDER)) / FILE) as connection:
        rows = connection.execute(
            "SELECT happened, level, look_seconds, automation_timing, budget_used_percent, watching, outline"
            " FROM budget_steps ORDER BY id"
        ).fetchall()
    assert [row[:4] + row[5:] for row in rows] == [
        ("down", 1, LOOK_SECONDS, AUTOMATIONS_FULL, WATCHING_QUIETER, "timed"),
        ("down", 2, LOOK_SECONDS, AUTOMATIONS_FULL, WATCHING_QUIETER, "sampled"),
    ]
    assert rows[0][4] == pytest.approx(150, abs=1)
    assert budget.unwritten == []


def test_the_measure_is_fifteen_minutes() -> None:
    assert MEASURE_SECONDS == 15 * 60


async def test_todays_steps_come_back_after_a_restart(hass: HomeAssistant, loaded_entry, budget) -> None:
    """The diagnostics list the whole day's steps, not only those since
    the last start; the level starts again at full detail (rules BUD-06,
    BUD-07)."""
    _minutes(budget, 30, OVER)
    assert budget.level == 2
    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    restored = loaded_entry.runtime_data.budget
    assert restored.level == 0
    # The day's steps, then the step back to full detail at the start
    # (three steps down and none back read as never finished).
    assert [(step.happened, step.level) for step in restored.steps_today] == [
        ("down", 1), ("down", 2), (HAPPENED_STARTED, 0)]
    back = restored.steps_today[-1]
    assert back.look_seconds == LOOK_SECONDS and back.automations == AUTOMATIONS_FULL
    assert back.watching == WATCHING_EVERY_LOOK
    assert restored.steps_today[1].watching == WATCHING_QUIETER, "read back from the file"
    assert back.seconds_per_hour == 0.0 and back.used_percent == 0.0, "nothing was measured for it"
    data = await async_get_config_entry_diagnostics(hass, loaded_entry)
    assert [step["level"] for step in data["budget"]["steps_today"]] == [1, 2, 0]


async def test_the_step_back_at_start_is_written_once(hass: HomeAssistant, loaded_entry, budget) -> None:
    """Written to the database, and not again at the next start, since
    the detection was already at full detail (rules BUD-06, BUD-07)."""
    import sqlite3
    from pathlib import Path

    from custom_components.latency_sentinel.database import FILE, FOLDER

    _minutes(budget, 30, OVER)
    await loaded_entry.runtime_data.async_write()
    for _ in range(2):
        assert await hass.config_entries.async_reload(loaded_entry.entry_id)
        await hass.async_block_till_done()
        await loaded_entry.runtime_data.async_write()
    with sqlite3.connect(Path(hass.config.path(FOLDER)) / FILE) as connection:
        rows = connection.execute("SELECT happened, level FROM budget_steps ORDER BY id").fetchall()
    assert rows == [("down", 1), ("down", 2), (HAPPENED_STARTED, 0)]


async def test_a_start_at_full_detail_records_no_step(hass: HomeAssistant, loaded_entry) -> None:
    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert loaded_entry.runtime_data.budget.steps_today == []


# ---------------------------------------------- what saves the most first


def _with_costs(budget: Budget, **per_hour: float) -> None:
    """Give each kind a cost of so many seconds an hour, on the clock."""
    watch = budget.watch
    watch.processor_seconds_by_kind = lambda: {
        kind: rate * budget.clock.now / 3600 for kind, rate in per_hour.items()
    }
    budget.stop()
    budget.start()


def _taken(budget: Budget) -> list[Rung]:
    return budget.rungs[: budget.level]


async def test_automation_timing_goes_before_an_outline_that_costs_almost_nothing(hass: HomeAssistant, budget) -> None:
    """A busy house: reading runs 20 seconds an hour, the outline half a
    second. Though the outline is not ticked and automation timing is, the
    outline waits until the rest have gone (rule BUD-03)."""
    _with_costs(budget, automations=20.0, outline=0.5, stalls=4.0)
    _minutes(budget, 15 * 7 + 1, OVER)
    assert _taken(budget) == [
        Rung("watching", WATCHING_QUIETER),
        Rung("automations", AUTOMATIONS_STALLED_ONLY),
        Rung("automations", AUTOMATIONS_PAUSED),
        Rung("stalls", 0.15),
        Rung("stalls", 0.2),
        Rung("outline", "sampled"),
        Rung("outline", "off"),
    ]


async def test_an_unticked_kind_worth_giving_up_still_goes_before_a_ticked_one(hass: HomeAssistant, budget) -> None:
    _with_costs(budget, automations=20.0, outline=3.0, stalls=4.0)
    _minutes(budget, 15 * 2 + 1, OVER)
    assert _taken(budget)[1] == Rung("outline", "sampled")


async def test_between_two_alike_the_one_that_saves_the_most_goes_first(hass: HomeAssistant, budget) -> None:
    """Both ticked: looking for stalls less often saves only the looks not
    made, a third of them, so it goes first only when that is more than
    automation timing uses."""
    _with_costs(budget, automations=2.0, outline=0.0, stalls=15.0)
    _minutes(budget, 15 * 2 + 1, OVER)
    assert _taken(budget)[1] == Rung("stalls", 0.15)
    _with_costs(budget, automations=6.0, outline=0.0, stalls=15.0)
    budget.change(20, ["stalls", "automations", "outline"])
    _minutes(budget, 15 * 2 + 1, OVER)
    assert _taken(budget)[1] == Rung("automations", AUTOMATIONS_STALLED_ONLY)


async def test_each_step_is_taken_once_and_given_back_in_turn(hass: HomeAssistant, budget) -> None:
    """Whatever the order, all seven are there, a kind's own steps stay in
    order, and the last taken is the first given back."""
    _with_costs(budget, automations=20.0, outline=0.5, stalls=4.0)
    _minutes(budget, 15 * 8, OVER)
    taken = _taken(budget)
    assert budget.level == 7 and sorted(map(str, taken)) == sorted(map(str, ladder(DEFAULT_FULL_DETAIL)))
    assert [r.setting for r in taken if r.kind == "stalls"] == [0.15, 0.2]
    assert [r.setting for r in taken if r.kind == "outline"] == ["sampled", "off"]
    _minutes(budget, 80, UNDER)
    assert budget.level == 6 and _taken(budget) == taken[:6]
