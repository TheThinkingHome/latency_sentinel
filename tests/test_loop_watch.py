# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_loop_watch.py, Version: 0.0.7 (2026-12-14)

"""The once-a-second check: it sees a stall at its length, keeps its
schedule, keeps start-up stalls apart, starts today again at midnight,
leaves nothing behind when off, caps its record and counts its own cost
(rules LOOP-01 to LOOP-08)."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from homeassistant.core import CoreState, HomeAssistant

from custom_components.latency_sentinel.cause import UNKNOWN
from custom_components.latency_sentinel.watchdog import LOOK_SECONDS
from custom_components.latency_sentinel.const import STALLS_KEPT_PER_DAY
from custom_components.latency_sentinel import loop_watch
from custom_components.latency_sentinel.loop_watch import LoopWatch

from .conftest import QUICK_INTERVAL_SECONDS
from .test_harness_timing import OVER_TOLERANCE_SECONDS, block_the_loop

# Long enough for the watchdog's next look to report a stall that ended.
AFTER_A_LOOK = LOOK_SECONDS + 0.05

# A stall long enough to be seen at two looks, so the watchdog times it.
SEEN_TWICE = 2 * LOOK_SECONDS + 0.1


def _watch(entry) -> LoopWatch:
    return entry.runtime_data


def _scheduled_checks(hass: HomeAssistant, watch: LoopWatch) -> int:
    """Count the checks waiting on the loop's own schedule."""
    return sum(
        1 for handle in hass.loop._scheduled  # noqa: SLF001
        if not handle.cancelled() and getattr(handle, "_callback", None) == watch._check
    )


async def test_a_quiet_loop_records_no_stall(hass: HomeAssistant, loaded_entry) -> None:
    watch = _watch(loaded_entry)
    await asyncio.sleep(0.5)
    assert watch.since_start.checks >= 7
    assert watch.since_start.stalls == 0
    assert watch.today_stalls == []


async def test_a_planted_stall_is_recorded_at_its_length(hass: HomeAssistant, loaded_entry) -> None:
    watch = _watch(loaded_entry)
    await asyncio.sleep(AFTER_A_LOOK)
    block_the_loop(SEEN_TWICE)
    await asyncio.sleep(AFTER_A_LOOK)
    assert watch.today.stalls == 1
    (stall,) = watch.today_stalls
    # The watchdog records it, within one look of its length
    # (rule LOOP-09); the check, had it recorded it, within one interval
    # (rule LOOP-02).
    low = SEEN_TWICE - max(QUICK_INTERVAL_SECONDS, LOOK_SECONDS)
    high = SEEN_TWICE + OVER_TOLERANCE_SECONDS
    print(f"planted {SEEN_TWICE:.3f} s, recorded {stall.seconds:.4f} s")
    assert low <= stall.seconds <= high
    assert stall.during_start_up is False
    assert watch.last_stall is stall
    assert watch.today.worst_seconds == stall.seconds


async def test_a_late_check_is_not_followed_by_catch_up_checks(hass: HomeAssistant, loaded_entry) -> None:
    watch = _watch(loaded_entry)
    await asyncio.sleep(AFTER_A_LOOK)
    before = watch.since_start.checks
    block_the_loop(0.5)
    await asyncio.sleep(0.01)
    after_stall = watch.since_start.checks
    # Ten intervals passed during the stall; only one check ran for them.
    assert after_stall - before <= 1
    await asyncio.sleep(0.5)
    assert 7 <= watch.since_start.checks - after_stall <= 11
    assert _scheduled_checks(hass, watch) == 1


async def test_a_stall_while_starting_is_kept_apart(hass: HomeAssistant, loaded_entry) -> None:
    watch = _watch(loaded_entry)
    hass.set_state(CoreState.starting)
    try:
        await asyncio.sleep(AFTER_A_LOOK)
        block_the_loop(SEEN_TWICE)
        await asyncio.sleep(AFTER_A_LOOK)
    finally:
        hass.set_state(CoreState.running)
    assert watch.today.start_up_stalls == 1
    assert watch.today.stalls == 0
    assert watch.today.worst_seconds == 0.0
    assert watch.last_stall is None
    assert watch.today_stalls[0].during_start_up is True


async def test_midnight_starts_today_again(hass: HomeAssistant, loaded_entry) -> None:
    watch = _watch(loaded_entry)
    await asyncio.sleep(AFTER_A_LOOK)
    block_the_loop(SEEN_TWICE)
    await asyncio.sleep(AFTER_A_LOOK)
    assert watch.today.stalls == 1
    watch.today_date = watch.today_date - timedelta(days=1)
    watch._midnight(None)
    assert watch.today.stalls == 0
    assert watch.today.checks == 0
    assert watch.today_stalls == []
    assert watch.last_stall is None
    assert watch.since_start.stalls == 1


async def test_the_same_day_is_not_started_again(hass: HomeAssistant, loaded_entry) -> None:
    watch = _watch(loaded_entry)
    await asyncio.sleep(AFTER_A_LOOK)
    block_the_loop(SEEN_TWICE)
    await asyncio.sleep(AFTER_A_LOOK)
    watch._midnight(None)
    assert watch.today.stalls == 1


async def test_off_leaves_nothing_scheduled_or_listening(hass: HomeAssistant, loaded_entry) -> None:
    watch = _watch(loaded_entry)
    await asyncio.sleep(AFTER_A_LOOK)
    assert _scheduled_checks(hass, watch) == 1
    watch.stop()
    assert _scheduled_checks(hass, watch) == 0
    assert watch._unsub_midnight is None
    checks = watch.since_start.checks
    await asyncio.sleep(0.2)
    assert watch.since_start.checks == checks


async def test_unloading_leaves_nothing_scheduled(hass: HomeAssistant, loaded_entry) -> None:
    watch = _watch(loaded_entry)
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert _scheduled_checks(hass, watch) == 0
    assert watch.monitoring is False


async def test_the_list_of_stalls_is_capped(hass: HomeAssistant, loaded_entry, monkeypatch) -> None:
    """Today's stalls are held up to the limit, the newest kept, and every
    stall still counted (rule LOOP-07)."""
    monkeypatch.setattr(loop_watch, "STALLS_HELD_PER_DAY", STALLS_KEPT_PER_DAY)
    watch = _watch(loaded_entry)
    for index in range(STALLS_KEPT_PER_DAY + 25):
        watch.record_stall(0.2 + index / 10000, UNKNOWN)
    assert len(watch.today_stalls) == STALLS_KEPT_PER_DAY
    assert watch.today_stalls[-1].seconds == pytest.approx(0.2 + (STALLS_KEPT_PER_DAY + 24) / 10000)
    assert watch.today.stalls == STALLS_KEPT_PER_DAY + 25


async def test_the_day_holds_more_stalls_than_the_download_lists(hass: HomeAssistant, loaded_entry) -> None:
    watch = _watch(loaded_entry)
    for _ in range(STALLS_KEPT_PER_DAY + 25):
        watch.record_stall(0.2, UNKNOWN)
    assert len(watch.today_stalls) == STALLS_KEPT_PER_DAY + 25


async def test_each_check_counts_its_own_cost(hass: HomeAssistant, loaded_entry) -> None:
    watch = _watch(loaded_entry)
    await asyncio.sleep(1.0)
    cost = watch.cost()
    print(f"own cost: {cost}")
    check = cost["check_on_event_loop"]
    assert cost["counted_since"] == "Latency Sentinel was loaded"
    assert check["checks"] >= 15
    assert 0 < check["mean_microseconds"] <= check["longest_microseconds"]
    assert cost["watchdog_thread"]["looks"] >= 0.8 / LOOK_SECONDS
    assert cost["watchdog_thread"]["processor_milliseconds"] > 0


async def test_each_part_of_a_look_is_timed(hass: HomeAssistant, loaded_entry) -> None:
    """Where a look's time goes, per look, beside its whole cost
    (rule LOOP-11)."""
    watch = _watch(loaded_entry)
    await asyncio.sleep(1.0)
    parts = watch.cost()["watchdog_thread"]["look_microseconds"]
    print(f"look parts: {parts}")
    assert parts["reading_every_threads_position"] > 0
    assert parts["walking_the_loops_stack"] > 0
    assert parts["awake_in_python"] >= parts["reading_every_threads_position"] + parts["walking_the_loops_stack"]
    # The queue, the workers and the recorder are each shown, and with
    # the rest of the look they add up to the look's time awake.
    named = ("reading_every_threads_position", "walking_the_loops_stack", "reading_the_loops_processor_clock",
             "watching_the_queue", "watching_the_workers", "watching_the_recorder", "the_rest_of_the_look")
    assert all(parts[name] >= 0 for name in named), parts
    assert parts["watching_the_queue"] > 0 and parts["the_rest_of_the_look"] > 0, parts
    assert abs(sum(parts[name] for name in named) - parts["awake_in_python"]) < 0.1, parts
    # Awake is timed by the wall clock and the look's processor time by
    # the thread's own clock, so a look that waits for a core while the
    # machine is busy counts that wait as awake: the two are not compared.
    assert parts["processor_per_look"] > 0
    assert parts["woke_late_by_milliseconds"] >= 0
    assert 0 <= parts["busy_looks_share"] <= 1
