# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_watchdog.py, Version: 0.1.0 (2026-12-24), build 3

"""The watchdog: it sees each stall, times it to within a look, names
what was running, asks nothing of the loop, and ends when told; a late
check it did not see is still recorded (rules LOOP-03, LOOP-06,
LOOP-09, CAUSE-01, CAUSE-02, CAUSE-05)."""

from __future__ import annotations

import asyncio
import importlib.util
import pathlib
import sys
import threading
import time

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.latency_sentinel.const import DOMAIN, NAME
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics
from custom_components.latency_sentinel.watchdog import LOOK_SECONDS, running_callback

from .conftest import QUICK_INTERVAL_SECONDS, watchdog_threads
from .test_harness_timing import OVER_TOLERANCE_SECONDS, block_the_loop

# A stall's length is the middle of what the looks allow: within one
# look either way, and the machine's own measured error on top.
WITHIN = LOOK_SECONDS + OVER_TOLERANCE_SECONDS

SLOW_ONE = pathlib.Path(__file__).parent / "fixtures" / "custom_components" / "slow_one" / "__init__.py"


def _slow_one():
    spec = importlib.util.spec_from_file_location("slow_one_stand_in", SLOW_ONE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_asyncio_still_runs_each_callback_where_the_watchdog_looks(hass: HomeAssistant) -> None:
    """The watchdog depends on how this Python's asyncio runs a callback;
    if that changes, this fails before a house does."""
    loop = asyncio.get_running_loop()
    found = loop.create_future()

    def inside_a_callback() -> None:
        found.set_result(running_callback(sys._current_frames()[threading.get_ident()]))

    loop.call_soon(inside_a_callback)
    frame = await found
    assert frame is not None
    assert frame.f_code.co_name == "_run"
    assert frame.f_code.co_filename.replace("\\", "/").endswith("asyncio/events.py")


@pytest.mark.parametrize("planted", [0.4, 1.0])
async def test_a_planted_stall_is_timed_to_within_a_look(hass: HomeAssistant, loaded_entry, planted) -> None:
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.3)
    block_the_loop(planted)
    await asyncio.sleep(0.4)
    assert watch.today.stalls == 1
    (stall,) = watch.today_stalls
    print(f"planted {planted:.3f} s, recorded {stall.seconds:.4f} s")
    assert abs(stall.seconds - planted) <= WITHIN


async def test_at_the_real_once_a_second_check_a_stall_is_not_read_short(hass: HomeAssistant) -> None:
    """With one check a second, the check alone read a 1.4 s stall as
    anything from 0.4 to 1.4 s; the watchdog reads it whole."""
    entry = MockConfigEntry(domain=DOMAIN, title=NAME)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    watch = entry.runtime_data
    assert watch.interval == 1.0
    await asyncio.sleep(0.75)
    block_the_loop(1.4)
    await asyncio.sleep(0.4)
    (stall,) = watch.today_stalls
    print(f"planted 1.400 s at the real interval, recorded {stall.seconds:.4f} s")
    assert abs(stall.seconds - 1.4) <= WITHIN


async def test_a_stall_under_the_floor_is_not_recorded(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.3)
    block_the_loop(0.05)
    await asyncio.sleep(0.4)
    assert watch.today_stalls == []


async def test_a_stall_names_the_integration_that_held_the_loop(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    slow_one = _slow_one()
    await asyncio.sleep(0.3)
    slow_one.hold_the_loop(0.5)
    await asyncio.sleep(0.4)
    (stall,) = watch.today_stalls
    assert stall.cause.integration == "slow_one"
    assert stall.cause.where[0].startswith("custom_components/slow_one/__init__.py:")
    assert stall.cause.where[0].endswith("in hold_the_loop")
    assert hass.states.get("sensor.latency_sentinel_last_stall").attributes["cause"] == "slow_one"


async def test_a_loop_held_without_working_is_still_named(hass: HomeAssistant, loaded_entry) -> None:
    """A blocking call holds the loop without using processor time, so
    an idle-looking loop is still read in full each few looks
    (rule LOOP-09)."""
    from custom_components.latency_sentinel.watchdog import FULL_READ_EVERY

    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.5)
    _slow_one().wait_on_the_loop(0.6)
    await asyncio.sleep(0.6)
    (stall,) = watch.today_stalls
    assert stall.cause.integration == "slow_one"
    # Its start is known only to within the looks that skipped the read.
    assert 0.6 - FULL_READ_EVERY * LOOK_SECONDS <= stall.seconds <= 0.6 + FULL_READ_EVERY * LOOK_SECONDS


async def test_an_idle_loop_is_not_read_at_most_looks(hass: HomeAssistant, loaded_entry) -> None:
    """While the loop works for almost none of a look, most looks skip
    reading every thread's position (rule LOOP-09)."""
    watch = loaded_entry.runtime_data
    await asyncio.sleep(1.5)
    parts = watch.cost()["watchdog_thread"]["look_microseconds"]
    assert parts["full_looks_share"] < 0.6


async def test_a_stall_seen_at_one_look_is_still_named(
    hass: HomeAssistant, loaded_entry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Too short to be seen at two looks: the check times it, and the one
    look that saw it names it (rule CAUSE-01). Looks a fifth of a second
    apart make a stall of 1.2 looks long enough for the check to time."""
    from custom_components.latency_sentinel import watchdog as watchdog_module
    from custom_components.latency_sentinel.loop_watch import CHECK_STALL_SETTLE_SECONDS

    monkeypatch.setattr(watchdog_module, "LOOK_SECONDS", 0.2)
    monkeypatch.setattr(watchdog_module, "HELD_LOOK_SECONDS", 0.35)
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.5)
    _slow_one().hold_the_loop(0.2 * 1.2)
    await asyncio.sleep(CHECK_STALL_SETTLE_SECONDS + 0.2)
    (stall,) = watch.today_stalls
    assert stall.cause.integration == "slow_one"


async def test_a_long_stall_takes_a_snapshot_each_second(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.3)
    block_the_loop(2.5)
    await asyncio.sleep(0.4)
    (stall,) = watch.today_stalls
    assert 2 <= stall.cause.snapshots <= 3


async def test_a_stall_from_code_of_no_integration_is_unknown(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.3)
    block_the_loop(0.4)
    await asyncio.sleep(0.4)
    (stall,) = watch.today_stalls
    assert stall.cause.integration is None
    assert stall.cause.snapshots >= 1


async def test_a_quiet_loop_is_looked_at_but_never_asked(hass: HomeAssistant, loaded_entry) -> None:
    """The thread looks once each look and schedules nothing on the
    loop while there is no stall."""
    watch = loaded_entry.runtime_data
    loop = asyncio.get_running_loop()
    await asyncio.sleep(0.3)
    looks = watch.watchdog.looks
    ready_before = len(loop._ready)  # noqa: SLF001
    await asyncio.sleep(1.0)
    looks_a_second = 1 / LOOK_SECONDS
    assert 0.7 * looks_a_second <= watch.watchdog.looks - looks <= 1.2 * looks_a_second
    assert watch.today_stalls == []
    assert len(loop._ready) <= ready_before + 1  # noqa: SLF001


async def test_off_ends_the_thread_without_waiting_on_the_loop(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.2)
    assert watchdog_threads()
    watch.stop()
    assert not watch.watchdog.running
    await asyncio.sleep(LOOK_SECONDS * 3)
    assert watchdog_threads() == []


async def test_a_stall_reported_after_off_is_dropped(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    watch.stop()
    watch._stall_ended(0.5, [])
    assert watch.today_stalls == []


async def test_home_assistant_stopping_stops_the_watchdog(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.2)
    hass.bus.async_fire("homeassistant_stop")
    await hass.async_block_till_done()
    assert not watch.monitoring
    await asyncio.sleep(LOOK_SECONDS * 3)
    assert watchdog_threads() == []


async def test_a_stall_seen_by_both_is_recorded_once(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.3)
    block_the_loop(0.4)
    await asyncio.sleep(0.9)
    (stall,) = watch.today_stalls
    assert stall.seen_by == "watchdog"


async def test_a_late_check_the_watchdog_missed_is_recorded(hass: HomeAssistant, loaded_entry) -> None:
    """Held where the watchdog could not look: here, the watchdog is
    stopped, as compiled code holding Python's lock would stop it."""
    watch = loaded_entry.runtime_data
    watch.watchdog.stop()
    await asyncio.sleep(LOOK_SECONDS * 3)
    block_the_loop(0.4)
    await asyncio.sleep(0.8)
    (stall,) = watch.today_stalls
    assert stall.seen_by == "check"
    assert stall.cause.integration is None
    assert 0.4 - QUICK_INTERVAL_SECONDS <= stall.seconds <= 0.4 + OVER_TOLERANCE_SECONDS
    assert watch.last_stall is stall


async def test_a_late_check_is_not_recorded_again_after_back_to_back_stalls(
    hass: HomeAssistant, loaded_entry
) -> None:
    """A late check the watchdog reported is not recorded a second time
    when a later stall is reported before the check is settled, as when
    one integration holds the loop again and again and the settling
    waits behind it (rule LOOP-03). The watchdog's stalls here are
    reported by hand, at chosen moments, as its thread would report
    them."""
    watch = loaded_entry.runtime_data
    watch.watchdog.stop()
    await asyncio.sleep(LOOK_SECONDS * 3)
    watch._stall_ended(0.3, [])
    watch._count(0.2)
    loop = hass.loop

    def report_while_the_loop_is_held() -> None:
        time.sleep(0.55)
        loop.call_soon_threadsafe(watch._stall_ended, 0.3, [])

    threading.Thread(target=report_while_the_loop_is_held, daemon=True).start()
    # Held past the settling time: the second report arrives first.
    block_the_loop(0.7)
    await asyncio.sleep(0.8)
    assert [stall.seen_by for stall in watch.today_stalls] == ["watchdog", "watchdog"]


async def test_off_cancels_a_late_check_waiting_to_be_settled(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    watch.watchdog.stop()
    await asyncio.sleep(LOOK_SECONDS * 3)
    block_the_loop(0.3)
    await asyncio.sleep(0.1)
    assert watch._settling
    watch.stop()
    assert watch._settling == set()
    await asyncio.sleep(0.7)
    assert watch.today_stalls == []


async def test_a_hold_of_all_of_python_is_recorded_and_named(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    slow_one = _slow_one()
    await asyncio.sleep(0.3)
    held = slow_one.hold_all_of_python(0.4)
    await asyncio.sleep(0.8)
    (stall,) = watch.today_stalls
    # A hold the watchdog woke into while the same callback still ran is
    # timed as that callback's stall (rule LOOP-10); either way it is
    # recorded once, named, and timed.
    assert stall.seen_by in ("held", "watchdog")
    assert stall.cause.integration == "slow_one"
    assert stall.cause.where[0].endswith("in hold_all_of_python")
    print(f"held {held:.3f} s, recorded {stall.seconds:.4f} s")
    assert abs(stall.seconds - held) <= LOOK_SECONDS + OVER_TOLERANCE_SECONDS


async def test_python_clearing_memory_is_named_as_the_cause(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    # Loaded in an earlier callback, so the hold begins the moment its
    # own does, before the watchdog can see that one running.
    slow_one = _slow_one()
    await asyncio.sleep(0.3)
    # Python's report of a clearing of memory that lasts through the hold.
    ends = time.monotonic() + 0.5
    watch.watchdog.cleanups.long.append((ends, 0.5, 2))
    slow_one.hold_all_of_python(0.5)
    await asyncio.sleep(0.8)
    (stall,) = watch.today_stalls
    assert stall.seen_by == "held"
    assert (stall.cause.integration, stall.cause.library) == ("python", None)
    assert "generation 2" in stall.cause.where[0]


async def test_a_clearing_of_memory_still_going_when_the_watchdog_wakes_is_named(
    hass: HomeAssistant, loaded_entry
) -> None:
    import gc

    watch = loaded_entry.runtime_data
    clock = watch.watchdog.cleanups
    # Loaded in an earlier callback, so the hold begins the moment its
    # own does, before the watchdog can see that one running.
    slow_one = _slow_one()
    await asyncio.sleep(0.3)
    # Python's own clearings would start and stop the clock meanwhile.
    gc.disable()
    try:
        clock("start", {"generation": 2})
        slow_one.hold_all_of_python(0.5)
        # The watchdog wakes before Python's report that the clearing ended.
        await asyncio.sleep(0.3)
        clock("stop", {"generation": 2})
    finally:
        gc.enable()
    await asyncio.sleep(0.5)
    (stall,) = watch.today_stalls
    assert stall.seen_by == "held"
    assert (stall.cause.integration, stall.cause.library) == ("python", None)
    assert "generation 2" in stall.cause.where[0]


def test_the_clearing_clock_is_never_named_as_a_cause() -> None:
    from custom_components.latency_sentinel.cause import name_cause
    from custom_components.latency_sentinel.watchdog import CleanupClock, without_the_clock

    code = CleanupClock.__call__.__code__
    snapshot = [
        (code.co_filename, code.co_firstlineno, code.co_name),
        ("/usr/lib/python3.14/site-packages/paho/mqtt/reasoncodes.py", 169, "getName"),
        ("/usr/src/homeassistant/homeassistant/components/mqtt/client.py", 900, "_handle"),
    ]
    cause = name_cause([without_the_clock(snapshot)])
    assert cause.integration == "mqtt"
    assert cause.library == "paho"
    assert not any("latency_sentinel" in line for line in cause.where)


async def test_a_hold_from_another_thread_is_not_blamed_on_the_loop(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.3)
    await hass.async_add_executor_job(_slow_one().hold_all_of_python, 0.4)
    await asyncio.sleep(0.8)
    (stall,) = watch.today_stalls
    assert stall.seen_by == "held"
    assert stall.cause.integration == "another_thread"


async def test_a_hold_with_the_whole_program_still_is_no_codes(
    hass: HomeAssistant, loaded_entry, monkeypatch
) -> None:
    """A machine that gives the program no time stops every thread, so
    no code is blamed (rule CAUSE-06)."""
    from custom_components.latency_sentinel import watchdog

    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.3)
    monkeypatch.setattr(watchdog.time, "process_time", lambda: 5.0)
    # A few looks by the stopped clock before the hold.
    await asyncio.sleep(0.3)
    await hass.async_add_executor_job(_slow_one().hold_all_of_python, 0.4)
    await asyncio.sleep(0.8)
    (stall,) = watch.today_stalls
    assert (stall.seen_by, stall.cause.integration) == ("held", "paused")


def test_whose_hold_it_was_is_read_from_the_processor_time() -> None:
    from custom_components.latency_sentinel.cause import ANOTHER_THREAD, PAUSED
    from custom_components.latency_sentinel.watchdog import held_elsewhere

    for loop_worked, program_worked, waiting, whose in (
        (0.95, 1.0, False, None),
        (0.01, 1.0, False, ANOTHER_THREAD),
        (0.0, 0.002, False, PAUSED),
        # A machine so busy that the program got a quarter of its time.
        (0.24, 0.25, False, None),
        (0.01, 0.25, False, ANOTHER_THREAD),
        # A system that cannot give one thread's time.
        (None, 1.0, True, ANOTHER_THREAD),
        (None, 1.0, False, None),
    ):
        assert held_elsewhere(1.0, loop_worked, program_worked, waiting) is whose, (loop_worked, program_worked)


def test_python_reports_each_clearing_of_memory(monkeypatch) -> None:
    import gc

    from custom_components.latency_sentinel import watchdog

    monkeypatch.setattr(watchdog, "CLEANUP_KEPT_SECONDS", 0.0)
    clock = watchdog.CleanupClock()
    clock.start()
    try:
        gc.collect()
    finally:
        clock.stop()
    assert clock.count >= 1
    assert clock not in gc.callbacks
    ended, seconds, generation = clock.long[-1]
    assert generation == 2
    assert clock.during(ended - seconds, ended) == (seconds, 2)
    assert clock.during(ended + 1, ended + 2) is None


def test_an_idle_loop_is_not_walked() -> None:
    import selectors

    from custom_components.latency_sentinel.watchdog import is_waiting, running_callback

    selector = selectors.DefaultSelector()
    seen = []

    def trace(frame, event, arg):
        if event == "call" and frame.f_code.co_name == "select":
            seen.append(frame)
        return None

    sys.setprofile(trace)
    try:
        selector.select(0)
    finally:
        sys.setprofile(None)
        selector.close()
    assert seen and is_waiting(seen[0])
    assert running_callback(seen[0]) is None


async def test_a_hold_inside_a_longer_stall_is_recorded_once(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    slow_one = _slow_one()
    await asyncio.sleep(0.3)
    started = time.perf_counter()
    slow_one.hold_all_of_python(0.4)
    slow_one.hold_the_loop(0.4)
    planted = time.perf_counter() - started
    await asyncio.sleep(0.8)
    (stall,) = watch.today_stalls
    assert stall.seen_by == "watchdog"
    print(f"planted {planted:.3f} s, recorded {stall.seconds:.4f} s")
    assert abs(stall.seconds - planted) <= LOOK_SECONDS + OVER_TOLERANCE_SECONDS


async def test_a_hold_at_the_end_of_a_longer_stall_is_recorded_once(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    slow_one = _slow_one()
    await asyncio.sleep(0.3)
    started = time.perf_counter()
    slow_one.hold_the_loop(0.4)
    slow_one.hold_all_of_python(0.5)
    planted = time.perf_counter() - started
    await asyncio.sleep(0.8)
    (stall,) = watch.today_stalls
    assert stall.seen_by == "watchdog"
    print(f"planted {planted:.3f} s, recorded {stall.seconds:.4f} s")
    assert abs(stall.seconds - planted) <= LOOK_SECONDS + OVER_TOLERANCE_SECONDS


async def test_memory_cleared_inside_a_stall_is_kept_with_it(hass: HomeAssistant, loaded_entry) -> None:
    """A stall with Python clearing memory inside it keeps how long the
    clearing took, written and read back; its cause stays the code that
    was running (rule CAUSE-08)."""
    watch = loaded_entry.runtime_data
    watch._stall_ended(0.9, [[("custom_components/x/feed.py", 1, "decode")]], 0.58)
    watch._stall_ended(0.4, [], None)
    stalls = watch.today_stalls[-2:]
    assert [s.cleared_seconds for s in stalls] == [0.58, None]
    said = (await async_get_config_entry_diagnostics(hass, loaded_entry))["today_stalls"]["stalls"][-2:]
    assert [entry.get("garbage_collection_seconds") for entry in said] == [0.58, None]
    await watch.async_write()
    # Kept by the local day, which is not the UTC one for part of each day.
    _, stored = await watch.database.async_load_day(dt_util.as_local(stalls[0].ended).date())
    assert [s.cleared_seconds for s in stored[-2:]] == [0.58, None]


def test_the_watchdog_hands_a_clearing_inside_a_stall_to_the_loop() -> None:
    """The longest clearing between the look before the stall and the
    look after it goes with the stall (rule CAUSE-08)."""
    from custom_components.latency_sentinel.watchdog import CleanupClock

    clock = CleanupClock()
    clock.long.append((10.5, 0.6, 2))
    clock.long.append((20.0, 0.1, 0))
    assert clock.during(9.8, 10.9) == (0.6, 2)
    assert clock.during(11.0, 19.0) is None
