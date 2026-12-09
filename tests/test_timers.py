# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_timers.py, Version: 0.0.6 (2026-12-09)

"""Reading Home Assistant's own clock timers (rule AUTO-10)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.latency_sentinel.timers import ClockReader, clock_due, timer_due


@dataclass
class _Timer:
    time_match_expression: tuple[list[int], list[int], list[int]]
    microsecond: int
    local: bool = True


def _at(hour: int, minute: int, second: int, micro: int = 0) -> datetime:
    return dt_util.now().replace(hour=hour, minute=minute, second=second, microsecond=micro)


def test_the_due_moment_is_the_timers_second_and_its_point_into_it() -> None:
    every_minute_at_ten = _Timer(([10], list(range(60)), list(range(24))), 237_000)
    fired = _at(6, 30, 11, 400_000)
    assert timer_due([every_minute_at_ten], fired) == _at(6, 30, 10, 237_000)
    # Ran within its own second: the same second.
    assert timer_due([every_minute_at_ten], _at(6, 30, 10, 300_000)) == _at(6, 30, 10, 237_000)


def test_of_several_timers_the_latest_due_moment_is_taken() -> None:
    first = _Timer(([0], [30], [6]), 100_000)
    second = _Timer(([5], [30], [6]), 300_000)
    assert timer_due([first, second], _at(6, 30, 5, 900_000)) == _at(6, 30, 5, 300_000)


def test_none_due_within_a_minute_back_gives_none() -> None:
    assert timer_due([_Timer(([0], [0], [3]), 100_000)], _at(6, 30, 5)) is None


def test_a_fixed_time_from_the_automations_own_configuration() -> None:
    fired = _at(0, 0, 0, 551_000)
    assert clock_due(fired, "00:00:00") == _at(0, 0, 0)
    assert clock_due(fired, ["23:00", "00:00"]) == _at(0, 0, 0)
    assert clock_due(fired, "input_datetime.wake") is None
    assert clock_due(fired + timedelta(minutes=2), "00:00:00") is None


async def test_an_automations_clock_timers_are_read(hass: HomeAssistant) -> None:
    """Two fixed times and a pattern: three timers, each with the point
    into its second Home Assistant chose; none for an event trigger, and
    none for an automation not there."""
    assert await async_setup_component(hass, "automation", {"automation": [
        {"alias": "Clock", "id": "clock", "actions": [], "triggers": [
            {"trigger": "time", "at": ["03:40:00", "05:00:00"]}, {"trigger": "time_pattern", "minutes": "/5"}]},
        {"alias": "Event", "id": "event", "actions": [], "triggers": [{"trigger": "event", "event_type": "x"}]},
    ]})
    await hass.async_block_till_done()
    reader = ClockReader(hass)
    found = reader.timers("automation.clock")
    assert found is not None and len(found) == 3
    assert all(50_000 <= timer.microsecond <= 500_000 for timer in found)
    assert reader.timers("automation.event") == []
    assert reader.timers("automation.none") == []
    assert reader.warned is False
    await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)


async def test_a_helper_with_a_date_is_handed_over_exactly(hass: HomeAssistant) -> None:
    reader = ClockReader(hass)
    hass.states.async_set("input_datetime.wake", "07:00:00", {"has_date": False, "has_time": True})
    hass.states.async_set("input_datetime.trip", "2026-12-24 07:00:00", {"has_date": True, "has_time": True})
    hass.states.async_set("sensor.alarm", "2026-12-24T07:00:00+00:00", {"device_class": "timestamp"})
    assert reader.date_and_time("input_datetime.wake") is False
    assert reader.date_and_time("input_datetime.trip") is True
    assert reader.date_and_time("sensor.alarm") is True
