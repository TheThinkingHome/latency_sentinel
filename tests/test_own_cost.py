# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_own_cost.py, Version: 0.0.9 (2026-12-21)

"""Latency Sentinel's own processor time as a diagnostic sensor: the last
15 minutes in seconds per hour, the budget's own figure, on the quarter
hour; the last clock hour measured beside it; and the delay each check
adds to the loop (rules LOOP-08, CFG-04, BUD-08)."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.latency_sentinel.budget import Budget
from custom_components.latency_sentinel.const import DEFAULT_FULL_DETAIL
from pytest_homeassistant_custom_component.common import async_fire_time_changed

OWN = "sensor.latency_sentinel_own_processor_time_per_hour"


def _at(minute: int, hours_on: int = 0):
    """A clock time at this minute of the hour, in local time, as Home
    Assistant hands it to a clock-time listener."""
    local = dt_util.now().replace(second=0, microsecond=0) + timedelta(hours=hours_on)
    return local.replace(minute=minute)


def _measured_fully(watch) -> None:
    """Fifteen minutes measured, on a stand-in clock, so a quarter hour
    has a figure to show."""
    clock = [1000.0]
    # A stand-in for the time used, a tenth of a second a minute, so the
    # figure is 6 seconds an hour.
    extra = [0.0]
    used = watch.own_processor_seconds
    watch.own_processor_seconds = lambda: used() + extra[0]
    budget = Budget(watch, 20, DEFAULT_FULL_DETAIL, clock=lambda: clock[0])
    watch.budget.stop()
    watch.budget = budget
    budget.start()
    for _ in range(15):
        clock[0] += 60
        extra[0] += 0.1
        budget._note()
    assert budget.fully_measured


async def _the_hour_strikes(hass: HomeAssistant, watch, measured: bool = True) -> None:
    """The top of the hour: a quarter hour and the hour at once."""
    if measured:
        _measured_fully(watch)
    watch._on_minute(_at(0, 1))
    await hass.async_block_till_done()


async def test_no_value_before_the_first_update(hass: HomeAssistant, loaded_entry) -> None:
    state = hass.states.get(OWN)
    assert state.state == STATE_UNKNOWN
    assert state.attributes["friendly_name"] == "Latency Sentinel Own processor time per hour"
    assert state.attributes["unit_of_measurement"] == "s"


async def test_it_is_a_diagnostic_entity(hass: HomeAssistant, loaded_entry) -> None:
    assert er.async_get(hass).async_get(OWN).entity_category is EntityCategory.DIAGNOSTIC


async def test_the_figure_changes_when_the_clock_reaches_a_quarter_hour(hass: HomeAssistant, loaded_entry) -> None:
    await asyncio.sleep(0.5)
    assert hass.states.get(OWN).state == STATE_UNKNOWN
    _measured_fully(loaded_entry.runtime_data)
    now = dt_util.now()
    quarter = now.replace(minute=now.minute - now.minute % 15, second=0, microsecond=0) + timedelta(minutes=15)
    async_fire_time_changed(hass, quarter)
    await hass.async_block_till_done()
    assert float(hass.states.get(OWN).state) > 0


async def test_the_figure_is_the_budgets_own_and_waits_for_the_quarter(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.5)
    _measured_fully(watch)
    watch._on_minute(_at(7, 1))
    await hass.async_block_till_done()
    assert hass.states.get(OWN).state == STATE_UNKNOWN, "between quarters the value stays"
    assert watch.budget.measured_per_hour is not None
    watch._on_minute(_at(15, 1))
    await hass.async_block_till_done()
    state = hass.states.get(OWN)
    assert float(state.state) == pytest.approx(round(watch.budget.measured_per_hour, 3))
    assert state.attributes["budget_used_percent"] == pytest.approx(round(watch.budget.used_percent, 1))
    assert "last_hour_seconds" not in state.attributes, "the hour has not struck"


async def test_the_last_hour_is_the_time_used_measured(hass: HomeAssistant, loaded_entry) -> None:
    # A house west of Greenwich, so a local time and a UTC one differ.
    await hass.config.async_set_time_zone("America/Guayaquil")
    watch = loaded_entry.runtime_data
    started_with = watch._hour_mark[0]
    await asyncio.sleep(0.5)
    await _the_hour_strikes(hass, watch, measured=False)
    seconds, began, ended = watch.last_hour
    # The time used since the mark, as it stood when the hour struck: not
    # scaled to an hour.
    assert 0 < seconds <= watch.own_processor_seconds() - started_with
    assert seconds < 0.5
    attributes = hass.states.get(OWN).attributes
    assert attributes["last_hour_seconds"] == pytest.approx(round(seconds, 3))
    assert attributes["last_hour_to"] == dt_util.as_local(ended).isoformat(timespec="minutes")
    assert attributes["last_hour_from"] == dt_util.as_local(began).isoformat(timespec="minutes")
    shown = watch.cost()["last_hour"]
    assert shown["processor_seconds"] == pytest.approx(round(seconds, 3))
    # Both ends in UTC, as their labels say.
    assert shown["from_utc"].endswith("+00:00") and shown["to_utc"].endswith("+00:00"), shown
    # The next hour starts from where this one ended.
    watch._on_minute(_at(0, 2))
    await hass.async_block_till_done()
    assert watch.last_hour[1] == ended


async def test_it_shows_seconds_per_hour_and_per_minute(hass: HomeAssistant, loaded_entry) -> None:
    await asyncio.sleep(1.0)
    await _the_hour_strikes(hass, loaded_entry.runtime_data)
    state = hass.states.get(OWN)
    per_hour = float(state.state)
    print(f"own processor time in the harness: {per_hour:.3f} s per hour, {state.attributes}")
    assert per_hour > 0
    assert state.attributes["seconds_per_minute"] == pytest.approx(per_hour / 60, abs=1e-3)
    assert 0 < state.attributes["delay_per_check_microseconds"] <= state.attributes["longest_delay_microseconds"]


async def test_the_figure_is_the_watch_and_the_thread_together(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.7)
    # A database write and an automation read, as a house has within the
    # first second, so the figure is seen to count them too (rule LOOP-08).
    watch.database.write_processor_seconds += 0.004
    watch.automations.processor_seconds += 0.002
    # The watchdog's thread adds to its own total while this reads, so the
    # figure lies between the thread's total just before and just after.
    before = watch.watchdog.thread_cpu_seconds
    figure = watch.own_processor_seconds()
    after = watch.watchdog.thread_cpu_seconds
    rest = (
        watch.cost_total_seconds + watch.automations.processor_seconds + watch.database.write_processor_seconds
        + watch.alerts.processor_seconds + watch.steps.processor_seconds
    )
    assert rest + before - 1e-9 <= figure <= rest + after + 1e-9, (figure, rest, before, after)
    assert watch.watchdog.thread_cpu_seconds > 0


async def test_the_thread_total_carries_on_across_off_and_on(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.5)
    watch.stop()
    await asyncio.sleep(0.3)
    before = watch.watchdog.thread_cpu_seconds
    assert before > 0
    watch.start()
    await asyncio.sleep(0.5)
    assert watch.watchdog.thread_cpu_seconds > before


async def test_unavailable_while_off(hass: HomeAssistant, loaded_entry) -> None:
    await asyncio.sleep(0.7)
    await _the_hour_strikes(hass, loaded_entry.runtime_data)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.latency_sentinel_monitoring"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(OWN).state == STATE_UNAVAILABLE
    assert loaded_entry.runtime_data._unsub_own_cost is None


async def test_no_figure_until_fifteen_minutes_are_measured(hass: HomeAssistant, loaded_entry) -> None:
    """The minutes of a start never stand for a quarter hour."""
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.5)
    watch._on_minute(_at(15, 1))
    await hass.async_block_till_done()
    assert not watch.budget.fully_measured
    assert watch.budget.measured_per_hour is not None
    assert hass.states.get(OWN).state == STATE_UNKNOWN



async def test_set_up_is_timed_and_its_own_work_counted(hass: HomeAssistant, loaded_entry) -> None:
    """Each part of setting up, and Latency Sentinel's own work on the
    event loop in it, in the diagnostics (rule LOOP-08), so a long set-up
    on a house can be told apart from waiting while Home Assistant starts."""
    from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics

    set_up = loaded_entry.runtime_data.set_up
    assert list(set_up["parts_seconds"]) == [
        "opening the database", "reading today back", "reading versions", "setting up its entities",
        "adding the dashboard",
    ]
    assert all(seconds >= 0 for seconds in set_up["parts_seconds"].values())
    assert sum(set_up["parts_seconds"].values()) <= set_up["seconds"] + 0.002
    assert 0 < set_up["own_work_on_event_loop_milliseconds"] <= set_up["seconds"] * 1000 + 1
    data = await async_get_config_entry_diagnostics(hass, loaded_entry)
    assert data["set_up"] == set_up


async def test_reading_today_back_is_split_into_waiting_and_reading(hass: HomeAssistant, loaded_entry) -> None:
    """Of opening the database and reading today back, how long its jobs
    waited for a worker thread, how long they read and the processor time
    the reading used, so a slow start-up can be told apart from a slow
    file (rule LOOP-08)."""
    set_up = loaded_entry.runtime_data.set_up
    split = set_up["opening_and_reading_today_back_seconds"]
    assert set(split) == {"waiting_for_a_worker", "reading", "reading_processor"}
    assert all(seconds >= 0 for seconds in split.values())
    assert split["reading"] > 0
    assert split["reading"] <= set_up["seconds"] + 0.002
    # The processor time the reading used is part of its time, rounded.
    assert split["reading_processor"] <= split["reading"] + 0.002


async def test_time_waited_is_not_counted_as_own_work() -> None:
    """A part that only waits shows its time, but no work on the loop."""
    import asyncio

    from custom_components.latency_sentinel import SetUpClock

    clock = SetUpClock()
    await clock.wait(asyncio.sleep(0.2))
    clock.part("waiting")
    done = clock.done()
    assert done["parts_seconds"]["waiting"] >= 0.19
    assert done["own_work_on_event_loop_milliseconds"] < 20, done
