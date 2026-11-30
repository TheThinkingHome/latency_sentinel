# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_harness_timing.py, Version: 0.0.0 (2026-11-30)

"""The test harness times a stall truly, so a timing test can be trusted.

Latency Sentinel measures how late the event loop runs. Its tests can
only prove that if the loop's clock runs in real time under the
harness, and a stall planted on the loop is measured at its true
length (rules CODE-07, CODE-08). A frozen test clock is the trap: it
freezes the clocks a stall is measured with, and the last test shows
it does.
"""

from __future__ import annotations

import asyncio
import time

from homeassistant.core import HomeAssistant

# How far a planted stall's measured length may run over its true
# length. Measured on the build container, three runs on each harness:
# 0.5 ms to 5.5 ms over, never under, with one idle timer 23 ms late.
# This allows about twice that spike (rule CODE-08).
OVER_TOLERANCE_SECONDS = 0.050

# The delay before a planted stall begins, so the timer is scheduled
# first and is due while the stall runs.
DUE_AFTER_SECONDS = 0.020


def block_the_loop(seconds: float) -> None:
    """Hold the event loop by computing, the way a heavy integration does.

    A busy wait rather than a sleep: Home Assistant stops a sleep on
    the loop as a blocking call, and a real stall is work, not a sleep.
    """
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass


async def lateness_of_a_timer_during(stall_seconds: float) -> float:
    """Return how late a timer fired that fell due during a planted stall."""
    loop = asyncio.get_running_loop()
    due = loop.time() + DUE_AFTER_SECONDS
    fired: asyncio.Future[float] = loop.create_future()
    loop.call_at(due, lambda: fired.set_result(loop.time()))
    await asyncio.sleep(0)
    block_the_loop(stall_seconds)
    return await fired - due


async def test_the_loop_clock_runs_in_real_time(hass: HomeAssistant) -> None:
    loop = asyncio.get_running_loop()
    loop_start, counter_start = loop.time(), time.perf_counter()
    await asyncio.sleep(0.2)
    assert loop.time() - loop_start >= 0.19
    assert time.perf_counter() - counter_start >= 0.19


async def test_a_planted_stall_is_measured_at_its_length(hass: HomeAssistant) -> None:
    for planted in (0.1, 0.25, 0.5):
        expected = planted - DUE_AFTER_SECONDS
        lateness = await lateness_of_a_timer_during(planted)
        print(f"planted {planted:.3f} s, over by {(lateness - expected) * 1000:.2f} ms")
        assert expected <= lateness <= expected + OVER_TOLERANCE_SECONDS


async def test_a_frozen_clock_hides_a_stall(hass: HomeAssistant, freezer) -> None:
    before_counter, before_monotonic = time.perf_counter(), time.monotonic()
    for _ in range(2_000_000):
        pass
    assert time.perf_counter() == before_counter
    assert time.monotonic() == before_monotonic
