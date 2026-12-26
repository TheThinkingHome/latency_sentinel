# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_watchdog.py, Version: 0.1.2 (2026-12-26)

"""The watchdog: it sees each stall, times it to within a look, names
what was running, asks nothing of the loop, and ends when told; a late
check it did not see is still recorded (rules LOOP-03, LOOP-06,
LOOP-09, CAUSE-01, CAUSE-02, CAUSE-05)."""

from __future__ import annotations

import asyncio
import re
import importlib.util
import pathlib
import sys
import threading
import time

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.latency_sentinel.cause import WORKING_ON, came_upon
from custom_components.latency_sentinel.const import DOMAIN, NAME
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics
from custom_components.latency_sentinel.watchdog import LOOK_SECONDS, Sighting, running_callback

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


def test_the_programs_clock_takes_off_the_work_before_a_hold(monkeypatch) -> None:
    """Read twice a second, it still tells what the program worked over a
    hold: the loop's work before it is taken off exactly, the other
    threads' at their usual rate (rule CAUSE-06)."""
    from custom_components.latency_sentinel import watchdog

    program = 100.0
    monkeypatch.setattr(watchdog.time, "process_time", lambda: program)
    clock = watchdog.ProgramClock(0.0, 10.0)
    assert clock.due == watchdog.PROGRAM_READ_EVERY_SECONDS
    # Half a second: the loop worked 0.2 s, the other threads 0.05 s.
    program = 100.25
    clock.read(0.5, 10.2)
    # 0.4 s more of the same, then 0.5 s in which nothing worked.
    program = 100.25 + 0.16 + 0.04
    assert clock.over(0.9, 1.4, 10.36, 10.36) < 0.5 * watchdog.PROGRAM_SHARE_OF_A_HOLD
    # The next hold is another thread's, straight after.
    program += 0.5
    assert clock.over(1.4, 1.9, 10.36, 10.36) == pytest.approx(0.5)
    # And the loop's own.
    program += 0.5
    assert clock.over(1.9, 2.4, 10.36, 10.86) == pytest.approx(0.5)
    # A busy spell before a hold never hides the hold's own work.
    program += 0.5
    clock.read(2.9, 10.86)
    program += 0.3
    assert clock.over(3.3, 3.6, 10.86, 10.86) == pytest.approx(0.15)
    # A system that cannot give one thread's time.
    program = 200.0
    clock = watchdog.ProgramClock(0.0, None)
    program = 200.5
    assert clock.over(0.0, 0.5, None, None) == pytest.approx(0.5)


async def test_the_programs_clock_is_not_read_at_each_look(hass: HomeAssistant, loaded_entry, monkeypatch) -> None:
    """Asking for the whole program's time costs more than the loop's
    own clock on a house: 13 and 20 millionths of a second a look on two
    of them (rule CAUSE-06)."""
    from custom_components.latency_sentinel import watchdog

    read = []
    monkeypatch.setattr(watchdog.time, "process_time", lambda: read.append(1) or 5.0)
    looks = loaded_entry.runtime_data.watchdog.looks
    await asyncio.sleep(2.0)
    looks = loaded_entry.runtime_data.watchdog.looks - looks
    assert looks >= 10
    assert 2 <= len(read) <= looks / 3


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
    assert clock.inside(ended - seconds, ended) == (pytest.approx(seconds), 2)
    assert clock.inside(ended + 1, ended + 2) is None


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
    watch._stall_ended(0.9, [[("custom_components/x/feed.py", 1, "decode")]], (0.4, 2))
    watch._stall_ended(0.4, [], None)
    stalls = watch.today_stalls[-2:]
    assert [s.cleared_seconds for s in stalls] == [0.4, None]
    assert stalls[0].cause.integration == "x"
    said = (await async_get_config_entry_diagnostics(hass, loaded_entry))["today_stalls"]["stalls"][-2:]
    assert [entry.get("garbage_collection_seconds") for entry in said] == [0.4, None]
    await watch.async_write()
    # Kept by the local day, which is not the UTC one for part of each day.
    _, stored = await watch.database.async_load_day(dt_util.as_local(stalls[0].ended).date())
    assert [s.cleared_seconds for s in stored[-2:]] == [0.4, None]


async def test_a_stall_mostly_garbage_collection_is_named_for_it(hass: HomeAssistant, loaded_entry) -> None:
    """Garbage collected for half of a stall or more is its cause, and
    whose code it came upon is kept beside it, with that code's lines and
    what it was working on (rule CAUSE-08). A tester's ESPHome was named
    for two stalls of over 2 s that were nearly all collection."""
    watch = loaded_entry.runtime_data
    line = ("custom_components/x/feed.py", 1, "decode")
    watch._stall_ended(2.4, [[line, (WORKING_ON, 0, "entity:sensor.feed")]], (2.2, 2))
    watch._stall_ended(1.0, [[line]], (0.5, 2))
    watch._stall_ended(1.0, [[line]], (0.49, 2))
    watch._stall_ended(1.0, [], (3.0, 2))
    mostly, half, less, unknown = watch.today_stalls[-4:]
    assert [s.cause.integration for s in (mostly, half, less, unknown)] == ["python", "python", "x", "python"]
    assert came_upon(mostly.cause.where) == "x"
    assert mostly.cause.where[1:] == ("custom_components/x/feed.py:1 in decode",)
    assert mostly.cleared_seconds == 2.2
    # Nothing was caught: no one is named beside it.
    assert came_upon(unknown.cause.where) is None
    # Never more collected than the stall lasted.
    assert unknown.cleared_seconds == 1.0


async def test_only_garbage_collected_inside_a_stall_is_its_own(hass: HomeAssistant, loaded_entry) -> None:
    """The watchdog counts from a look before the stall to a look after
    it; a collection just before the stall began is not the stall's
    (rule CAUSE-08)."""
    watch = loaded_entry.runtime_data
    line = ("custom_components/x/feed.py", 1, "decode")
    now = hass.loop.time()
    watch.watchdog.cleanups.long.append((now - 0.41, 0.3, 2))
    watch._stall_ended(0.4, [[line]], (0.3, 2), sighting=Sighting(now - 0.41, now - 0.39, now, now))
    stall = watch.today_stalls[-1]
    assert stall.cause.integration == "x"
    assert stall.cleared_seconds is None


async def test_a_hold_with_a_little_garbage_collection_is_not_named_for_it(hass: HomeAssistant, loaded_entry) -> None:
    """A hold of all of Python is garbage collection's only when that was
    half of it or more (rule CAUSE-07); less is said beside it."""
    watch = loaded_entry.runtime_data
    line = ("custom_components/x/feed.py", 1, "decode")
    watch._python_held(1.0, [line], None, (0.1, 2))
    watch._python_held(1.0, [line], None, (0.9, 2))
    little, most = watch.today_stalls[-2:]
    assert (little.cause.integration, little.cleared_seconds) == ("x", 0.1)
    assert (most.cause.integration, most.cleared_seconds) == ("python", None)


class _LetsGo:
    """Garbage whose clearing holds Python, lets go of it for longer than
    a look, then holds it again, as a large collection can."""

    def __init__(self, slow_one) -> None:
        self.myself = self
        self.slow_one = slow_one

    def __del__(self) -> None:
        self.slow_one.hold_all_of_python(0.5)
        time.sleep(0.15)
        self.slow_one.hold_all_of_python(0.45)


async def test_a_collection_that_lets_go_of_python_midway_is_one_stall(hass: HomeAssistant, loaded_entry) -> None:
    """One garbage collection is one stall, though the watchdog woke in
    the middle of it (rule LOOP-10). A tester's file had one recorded as
    1.658 s and then 0.363 s, five times in a night."""
    import gc

    watch = loaded_entry.runtime_data
    slow_one = _slow_one()
    await asyncio.sleep(0.3)
    gc.collect()
    before = len(watch.today_stalls)

    def collect() -> None:
        _LetsGo(slow_one)
        gc.collect()

    started = time.perf_counter()
    await hass.async_add_executor_job(collect)
    planted = time.perf_counter() - started
    await asyncio.sleep(0.6)
    (stall,) = watch.today_stalls[before:]
    assert stall.cause.integration == "python"
    print(f"planted {planted:.3f} s, recorded {stall.seconds:.4f} s")
    assert abs(stall.seconds - planted) <= LOOK_SECONDS + OVER_TOLERANCE_SECONDS


async def test_a_late_check_waits_for_the_watchdogs_next_look(hass: HomeAssistant, loaded_entry) -> None:
    """All of Python held as a stall ends keeps the watchdog from telling
    of the stall. A check late in it is settled only once the watchdog
    has looked, so the stall is not recorded twice (rule LOOP-03)."""
    watch = loaded_entry.runtime_data
    before = len(watch.today_stalls)
    ran_at = hass.loop.time()
    # The watchdog has not looked since the check ran.
    watch._settle_late_check(ran_at, 0.6)
    assert len(watch.today_stalls) == before
    assert watch._settling
    # Its look tells of the stall: the check is the same one.
    watch._stall_ended(0.62, [])
    await asyncio.sleep(0.7)
    assert [s.seen_by for s in watch.today_stalls[before:]] == ["watchdog"]


async def test_a_stall_told_of_late_is_the_same_as_its_late_check(hass: HomeAssistant, loaded_entry) -> None:
    """The watchdog, kept from its look by a hold straight after a stall,
    tells of it 0.7 s late: the check late in it is still the same stall
    (rule LOOP-03)."""
    watch = loaded_entry.runtime_data
    before = len(watch.today_stalls)
    now = hass.loop.time()
    ran_at = now - 0.7
    watch.watchdog.looked_at = now
    watch._stall_ended(0.62, [], sighting=Sighting(ran_at - 0.7, ran_at - 0.6, ran_at - 0.05, now))
    watch._settle_late_check(ran_at, 0.6)
    assert [s.seen_by for s in watch.today_stalls[before:]] == ["watchdog"]


async def test_a_late_check_the_watchdog_looked_after_is_recorded(hass: HomeAssistant, loaded_entry) -> None:
    """With nothing told by the look after it, the late check is its own
    stall, once (rule LOOP-03); one that was mostly garbage collection is
    named for it (rule CAUSE-08)."""
    watch = loaded_entry.runtime_data
    before = len(watch.today_stalls)
    ran_at = hass.loop.time()
    watch._settle_late_check(ran_at, 0.6)
    await asyncio.sleep(0.7)
    watch.watchdog.cleanups.long.append((ran_at + 10.0, 0.5, 2))
    watch.watchdog.looked_at = ran_at + 20.0
    watch._settle_late_check(ran_at + 10.05, 0.6)
    assert [(s.seen_by, s.cause.integration) for s in watch.today_stalls[before:]] == [
        ("check", None), ("check", "python")]
    assert watch.today_stalls[-1].cleared_seconds == pytest.approx(0.5)


def test_the_clock_adds_up_what_was_collected_inside_a_stall() -> None:
    """Only what fell inside the stretch counts, collections together
    (rule CAUSE-08), and one still going counts so far."""
    from custom_components.latency_sentinel.watchdog import CleanupClock

    clock = CleanupClock()
    clock.long.append((10.5, 0.6, 2))
    clock.long.append((11.0, 0.2, 1))
    assert clock.inside(10.1, 10.9) == (pytest.approx(0.5), 2)
    assert clock.inside(12.0, 13.0) is None
    assert clock.went_on_from(10.2, 12.0) == 10.5
    assert clock.went_on_from(10.6, 12.0) is None
    clock.running = (20.0, 2)
    assert clock.went_on_from(20.1, 20.5) == 20.5
    assert clock.inside(19.0, 20.5) == (pytest.approx(0.5), 2)
    # Its end written down while it is still said to run: counted once.
    clock.long.append((20.5, 0.5, 2))
    assert clock.inside(19.0, 20.6) == (pytest.approx(0.5), 2)


class _LetsGoForLong:
    """Garbage whose clearing holds Python twice, and lets the loop work
    for a second in between."""

    def __init__(self, slow_one) -> None:
        self.myself = self
        self.slow_one = slow_one

    def __del__(self) -> None:
        self.slow_one.hold_all_of_python(0.9)
        time.sleep(1.0)
        self.slow_one.hold_all_of_python(0.4)


async def test_a_collections_line_never_says_more_than_the_stall(hass: HomeAssistant, loaded_entry) -> None:
    """A collection of 2.3 s that lets Home Assistant work for a second
    is two stalls, and each one's line says the part inside it (rules
    CAUSE-07, LOOP-10). A tester's file had 2.207 s on a stall of 0.395 s."""
    import gc

    watch = loaded_entry.runtime_data
    slow_one = _slow_one()
    await asyncio.sleep(0.3)
    gc.collect()
    before = len(watch.today_stalls)

    def collect() -> None:
        _LetsGoForLong(slow_one)
        gc.collect()

    await hass.async_add_executor_job(collect)
    await asyncio.sleep(0.8)
    stalls = [s for s in watch.today_stalls[before:] if s.cause.integration == "python"]
    # The second in which Home Assistant worked is in neither.
    assert [round(s.seconds, 1) for s in stalls] == [pytest.approx(0.9, abs=0.2), pytest.approx(0.4, abs=0.2)]
    for stall in stalls:
        said = float(re.search(r"generation 2, ([0-9.]+) s", stall.cause.where[0]).group(1))
        assert said <= stall.seconds + 0.001, (said, stall)
