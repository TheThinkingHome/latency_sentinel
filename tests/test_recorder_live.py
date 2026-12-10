# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_recorder_live.py, Version: 0.0.6 (2026-12-10)

"""The recorder falling behind, with Home Assistant's own recorder: a
burst of changes it cannot write as fast as they come is measured and
told once, and never counted as a stall (rule LOOP-14)."""

from __future__ import annotations

import asyncio
import time
from collections import deque

import pytest
from homeassistant.core import HomeAssistant

from custom_components.latency_sentinel import events
from custom_components.latency_sentinel.recorder_watch import marker_class, readable
from custom_components.latency_sentinel.watchdog import LOOK_SECONDS


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_mock, enable_custom_integrations) -> None:
    """The recorder is set up before Home Assistant starts, as the harness
    requires, then this integration is found as usual."""


async def test_the_recorder_behind_is_measured_and_told(
    recorder_mock, hass: HomeAssistant, loaded_entry
) -> None:
    """A burst of changes the recorder cannot write as fast as they come:
    how far behind it fell, measured by its markers, told once, and never
    counted as a stall."""
    from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415

    watch = loaded_entry.runtime_data
    recorder = get_instance(hass)
    assert readable(recorder) and watch.watchdog.recorder is not None
    stalls_before = watch.today.stalls
    sent = time.monotonic()
    for i in range(6000):
        hass.states.async_set(f"sensor.burst_{i % 300}", str(i))
        if i % 200 == 0:
            await asyncio.sleep(0)
    marker = marker_class()
    recorder.queue_task(marker(sent, arrived_deque := deque()))
    for _ in range(600):
        await asyncio.sleep(0.05)
        if arrived_deque and not recorder.backlog and not watch.watchdog.recorder.going:
            break
    await asyncio.sleep(LOOK_SECONDS * 5)
    told = [h for h in watch.happenings.unwritten if h.kind == events.RECORDER_BEHIND]
    waited = arrived_deque[0][1] - arrived_deque[0][0]
    if waited < 5:
        # The build machine wrote faster than the floor: nothing to tell.
        assert told == [], told
        return
    assert len(told) == 1, told
    behind_ms, lasted_ms, peak = (int(p) for p in told[0].detail.split("|")[:3])
    assert behind_ms / 1000 >= waited - LOOK_SECONDS * 2, (behind_ms, waited)
    assert peak > 1000
    assert watch.today.stalls == stalls_before


async def test_what_the_recorder_was_doing_is_told(recorder_mock, hass: HomeAssistant, loaded_entry, monkeypatch) -> None:
    """The recorder held 7 s working out statistics while changes keep
    coming: told once, with the step it was on (rule LOOP-14)."""
    from homeassistant.components.recorder import statistics, tasks  # noqa: PLC0415
    from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    def slow_statistics(*args, **kwargs) -> bool:
        time.sleep(7)
        return True

    monkeypatch.setattr(statistics, "compile_statistics", slow_statistics)
    watch = loaded_entry.runtime_data
    get_instance(hass).queue_task(tasks.StatisticsTask(dt_util.utcnow(), False))
    for i in range(80):
        hass.states.async_set("sensor.while_held", str(i))
        await asyncio.sleep(0.1)
    for _ in range(100):
        told = [h for h in watch.happenings.unwritten if h.kind == events.RECORDER_BEHIND]
        if told:
            break
        await asyncio.sleep(0.1)
    assert len(told) == 1, told
    behind_ms, _lasted, _peak, step = told[0].detail.split("|")
    assert int(behind_ms) >= 5000 and step == "statistics", told[0].detail
