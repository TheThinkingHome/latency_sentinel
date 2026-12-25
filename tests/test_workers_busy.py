# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_workers_busy.py, Version: 0.1.1 (2026-12-25)

"""Waits for a worker thread: every worker busy and jobs waiting for one.
Timed as a stall is, named for whose jobs held the workers, listed apart
from the stalls and never counted as one, and switched off with one
message when the workers cannot be read (rule LOOP-13)."""

from __future__ import annotations

import asyncio
import functools
import gc
import importlib.util
import logging
import pathlib
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from types import SimpleNamespace

from homeassistant.core import HomeAssistant

from custom_components.latency_sentinel.cause import MANY, SEEN_BY_WORKERS, piled_up, workers_busy
from custom_components.latency_sentinel.database import StoredStall
from custom_components.latency_sentinel.figures import _build_rows
from custom_components.latency_sentinel.watchdog import LOOK_SECONDS, Watchdog
from custom_components.latency_sentinel.workers import POOL_ATTRIBUTE, WorkerWatch, busy_owners, readable

from .test_harness_timing import OVER_TOLERANCE_SECONDS

SLOW_ONE = pathlib.Path(__file__).parent / "fixtures" / "custom_components" / "slow_one" / "__init__.py"
WITHIN = LOOK_SECONDS + OVER_TOLERANCE_SECONDS


@functools.cache
def _slow_one():
    """The stand-in integration, loaded once."""
    spec = importlib.util.spec_from_file_location("slow_one_stand_in", SLOW_ONE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Line:
    """A stand-in for the line of waiting jobs: only its length."""

    def __init__(self) -> None:
        self.waiting = 0

    def qsize(self) -> int:
        return self.waiting


class _Pool:
    """A stand-in for a pool of worker threads."""

    def __init__(self, workers: int = 4) -> None:
        self._work_queue = _Line()
        self._threads: set = set()
        self._max_workers = workers


def _full(pool: _Pool, waiting: int) -> None:
    pool._threads = [SimpleNamespace(ident=-1 - i) for i in range(pool._max_workers)]
    pool._work_queue.waiting = waiting


def test_python_keeps_the_pool_where_the_watchdog_reads_it() -> None:
    """The loop's pool, once given, is where the watchdog reads it, and
    its line can be counted."""
    loop = asyncio.new_event_loop()
    try:
        assert getattr(loop, POOL_ATTRIBUTE) is None
        pool = ThreadPoolExecutor(max_workers=2)
        loop.set_default_executor(pool)
        assert getattr(loop, POOL_ATTRIBUTE) is pool
        assert readable(pool)
        pool.shutdown()
    finally:
        loop.close()


def test_a_wait_is_timed_as_a_stall_is_timed() -> None:
    """Jobs waiting with every worker busy at looks 1.0 and 1.1, the line
    empty at 1.2, after a look at 0.9: between 0.1 and 0.3 s, so 0.2 s,
    with the most seen waiting."""
    pool = _Pool()
    watch = WorkerWatch(pool)
    _full(pool, 3)
    assert watch.look(1.0, 0.9, held_all=False) is None
    pool._work_queue.waiting = 7
    assert watch.look(1.1, 1.0, held_all=False) is None
    pool._work_queue.waiting = 0
    seconds, peak, _owners = watch.look(1.2, 1.1, held_all=False)
    assert abs(seconds - 0.2) < 1e-9 and peak == 7


def test_one_look_or_free_workers_is_no_wait() -> None:
    """Seen at one look only, or with a worker free to take the job, it
    is not a wait for the workers."""
    pool = _Pool()
    watch = WorkerWatch(pool)
    _full(pool, 3)
    watch.look(1.0, 0.9, held_all=False)
    pool._work_queue.waiting = 0
    assert watch.look(1.1, 1.0, held_all=False) is None
    pool._threads = set()
    pool._work_queue.waiting = 3
    for at in (1.2, 1.3, 1.4):
        watch.look(at, at - 0.1, held_all=False)
    pool._work_queue.waiting = 0
    assert watch.look(1.5, 1.4, held_all=False) is None


def test_a_wait_while_all_of_python_is_held_is_left_to_that_hold() -> None:
    pool = _Pool()
    watch = WorkerWatch(pool)
    _full(pool, 3)
    watch.look(1.0, 0.9, held_all=False)
    watch.look(1.5, 1.0, held_all=True)
    pool._work_queue.waiting = 0
    assert watch.look(1.6, 1.5, held_all=False) is None


def test_a_pool_that_cannot_be_read_passes_the_look_over() -> None:
    class Broken(_Pool):
        @property
        def _threads(self):
            raise RuntimeError("Set changed size during iteration")

        @_threads.setter
        def _threads(self, value) -> None:
            pass

    assert WorkerWatch(Broken()).look(1.0, 0.9, held_all=False) is None


def test_whose_jobs_held_the_workers_is_read_from_the_busy_workers() -> None:
    """Each busy worker named for the integration whose code it runs."""
    slow_one = _slow_one()
    release = threading.Event()
    pool = ThreadPoolExecutor(max_workers=3)
    try:
        for _ in range(3):
            pool.submit(slow_one.busy_worker, release)
        for _ in range(50):
            if len(pool._threads) == 3:
                break
            threading.Event().wait(0.01)
        threading.Event().wait(0.05)
        assert busy_owners(pool) == [("slow_one", 3)]
    finally:
        release.set()
        pool.shutdown()


def test_a_cause_is_one_integration_only_with_half_the_work() -> None:
    """Named for an integration with at least half of the work counted,
    or many sources; not known only when none of it could be read
    (rules LOOP-12, LOOP-13)."""
    assert piled_up([("homeassistant", 200)]).integration == "homeassistant"
    assert piled_up([("mqtt", 15), ("unknown", 15)]).integration == "mqtt"
    assert piled_up([("library:aiodns", 14), ("event_loop", 12), ("wyoming", 2)]).integration == MANY
    assert piled_up([("unknown", 30)]).integration is None
    busy = workers_busy([("zha", 40), ("google_drive", 20), ("unknown", 4)])
    assert busy.integration == "zha"
    assert busy.where == ("zha: 40 busy", "google_drive: 20 busy", "unknown: 4 busy", "others: 0 busy")


def test_a_pool_that_cannot_be_read_is_said_once(caplog) -> None:
    """No pool yet: asked again later, nothing said. A pool that cannot
    be read: one message, and no watch (rule LOOP-13)."""

    class Loop:
        _default_executor = None

    loop = Loop()
    watchdog = Watchdog(loop, lambda *args: None, on_workers=lambda *args: None)
    with caplog.at_level(logging.WARNING):
        watchdog._watch_workers()
        assert watchdog.workers is None and not caplog.records
        loop._default_executor = object()
        watchdog._watch_workers()
        watchdog._watch_workers()
    assert watchdog.workers is None
    assert [r.message for r in caplog.records].count(caplog.records[0].message) == 1
    assert "worker threads" in caplog.records[0].message


def test_a_wait_is_listed_but_not_counted() -> None:
    """Listed with its own mark, but not in the count of stalls, the time
    held up, the longest, or any cause's share (rule LOOP-13)."""
    ended = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)

    def kept(seen_by: str, seconds: float, integration: str, minute: int) -> StoredStall:
        return StoredStall(
            "2026-12-09", ended.replace(minute=minute).isoformat(), seconds, False, seen_by, integration, None,
            [], 0, 0.1, None, 5 if seen_by == SEEN_BY_WORKERS else None,
        )

    stalls = [kept("watchdog", 0.3, "mqtt", 1), kept(SEEN_BY_WORKERS, 2.0, "zha", 2)]
    built = _build_rows(stalls, [], {"mqtt": "MQTT", "zha": "ZHA"})
    assert built["figures"]["stalls"] == 1
    assert built["figures"]["held_seconds"] == 0.3
    assert built["figures"]["longest_seconds"] == 0.3
    assert built["figures"]["workers_busy"] == 1
    assert [row[8] for row in built["rows"]] == [1, 0]
    assert [built["causes"][c["cause"]]["domain"] for c in built["by_cause"]] == ["mqtt"]


async def test_every_worker_busy_is_one_wait_named_and_not_a_stall(hass: HomeAssistant, loaded_entry) -> None:
    """Every worker thread held by one integration's jobs for about half
    a second, with more jobs waiting: one wait for the workers, timed to
    within a look, named for that integration, and not counted as a
    stall, nor as a late check."""
    watch = loaded_entry.runtime_data
    slow_one = _slow_one()
    await hass.async_add_executor_job(lambda: None)
    pool = getattr(hass.loop, POOL_ATTRIBUTE)
    assert pool is not None and readable(pool)
    stalls_before = watch.today.stalls
    release = threading.Event()
    gc.collect()
    gc.disable()
    try:
        await asyncio.sleep(LOOK_SECONDS * 3)
        jobs = [hass.loop.run_in_executor(None, slow_one.busy_worker, release) for _ in range(pool._max_workers + 20)]
        started = hass.loop.time()
        await asyncio.sleep(0.5)
        release.set()
        await asyncio.gather(*jobs)
        waited = hass.loop.time() - started
        await asyncio.sleep(0.6)
    finally:
        release.set()
        gc.enable()
    busy = [stall for stall in watch.today_stalls if stall.seen_by == SEEN_BY_WORKERS]
    assert len(busy) == 1, watch.today_stalls
    (wait,) = busy
    assert abs(wait.seconds - waited) <= WITHIN, (wait.seconds, waited)
    assert wait.cause.integration == "slow_one"
    assert wait.waiting_peak is not None and wait.waiting_peak >= 1
    assert watch.today.stalls == stalls_before, "not counted as a stall"
    assert [stall for stall in watch.today_stalls if stall.seen_by == "check"] == []
    assert watch.last_stall is None or watch.last_stall.seen_by != SEEN_BY_WORKERS
