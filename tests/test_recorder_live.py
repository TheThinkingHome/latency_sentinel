# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_recorder_live.py, Version: 0.1.4 (2026-12-27)

"""The recorder falling behind, with Home Assistant's own recorder: a
burst of changes it cannot write as fast as they come is measured and
told once, and never counted as a stall (rule LOOP-14)."""

from __future__ import annotations

import asyncio
import time

import pytest
from homeassistant.core import HomeAssistant

from custom_components.latency_sentinel import events
from custom_components.latency_sentinel.recorder_watch import readable


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_mock, enable_custom_integrations) -> None:
    """The recorder is set up before Home Assistant starts, as the harness
    requires, then this integration is found as usual."""


async def test_the_recorder_behind_is_measured_and_told(
    recorder_mock, hass: HomeAssistant, loaded_entry
) -> None:
    """The recorder held 6 s while a burst of 3,000 changes comes in: how
    far behind it fell, measured by its markers, told once, and never
    counted as a stall. Held on purpose, so the test is never left near
    the 5 s line by how fast the machine happens to write."""
    from homeassistant.components.recorder.tasks import RecorderTask  # noqa: PLC0415
    from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415

    class HoldTheRecorder(RecorderTask):
        commit_before = False

        def run(self, instance) -> None:
            time.sleep(6)

    watch = loaded_entry.runtime_data
    recorder = get_instance(hass)
    assert readable(recorder) and watch.watchdog.recorder is not None
    stalls_before = watch.today.stalls
    held_at = time.monotonic()
    recorder.queue_task(HoldTheRecorder())
    for i in range(3000):
        hass.states.async_set(f"sensor.burst_{i % 300}", str(i))
        if i % 200 == 0:
            await asyncio.sleep(0)
    for _ in range(300):
        told = [h for h in watch.happenings.unwritten if h.kind == events.RECORDER_BEHIND]
        if told:
            break
        await asyncio.sleep(0.05)
    assert len(told) == 1, told
    behind_ms, lasted_ms, peak = (int(p) for p in told[0].detail.split("|")[:3])
    assert 5900 <= behind_ms <= (time.monotonic() - held_at) * 1000, behind_ms
    assert lasted_ms >= 5000 and peak > 1000, told[0].detail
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
    behind_ms, _lasted, _peak, step = told[0].detail.split("|")[:4]
    assert int(behind_ms) >= 5000 and step == "statistics", told[0].detail


async def _told_behind(hass: HomeAssistant, watch, change, seconds: float = 7.0) -> list[str]:
    """The recorder held while `change` is called over and over, then the
    parts of the line told."""
    from homeassistant.components.recorder.tasks import RecorderTask  # noqa: PLC0415
    from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415

    class HoldTheRecorder(RecorderTask):
        commit_before = False

        def run(self, instance) -> None:
            time.sleep(seconds)

    get_instance(hass).queue_task(HoldTheRecorder())
    ends = time.monotonic() + seconds - 0.5
    i = 0
    while time.monotonic() < ends:
        change(i)
        i += 1
        await asyncio.sleep(0.005)
    for _ in range(300):
        told = [h for h in watch.happenings.unwritten if h.kind == events.RECORDER_BEHIND]
        if told:
            break
        await asyncio.sleep(0.05)
    assert len(told) == 1, told
    await asyncio.sleep(0.3)
    # Nothing listens once it is over.
    assert watch.writers._unsub is None and not watch.writers.counts
    return told[0].detail.split("|")


async def test_the_entity_that_filled_the_line_is_named(recorder_mock, hass: HomeAssistant, loaded_entry) -> None:
    """One entity changing over and over among others (rule LOOP-14)."""
    def change(i: int) -> None:
        hass.states.async_set("cover.porch", "open" if i % 2 else "closed")
        if i % 4 == 0:
            hass.states.async_set("sensor.other", str(i))

    parts = await _told_behind(hass, loaded_entry.runtime_data, change)
    assert parts[4] == "cover.porch" and len(parts) == 7
    assert 0.75 <= int(parts[5]) / int(parts[6]) <= 0.85, parts


async def test_the_events_that_filled_the_line_are_named(recorder_mock, hass: HomeAssistant, loaded_entry) -> None:
    parts = await _told_behind(
        hass, loaded_entry.runtime_data, lambda i: hass.bus.async_fire("busy_remote", {"press": i})
    )
    assert parts[4] == "e:busy_remote"


async def test_nothing_is_named_when_nothing_made_most_of_it(recorder_mock, hass: HomeAssistant, loaded_entry) -> None:
    parts = await _told_behind(
        hass, loaded_entry.runtime_data, lambda i: hass.states.async_set(f"sensor.many_{i % 50}", str(i))
    )
    assert len(parts) == 4, parts
