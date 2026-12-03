# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/loop_watch.py, Version: 0.0.1 (2026-12-03)

"""How late Home Assistant's event loop runs, and each time it stalls.

Two measures run together while monitoring is on. A check is due each
second on a fixed schedule, and how late it ran is counted in its range:
that is the spread of how late Home Assistant runs (rules LOOP-01,
LOOP-02). The watchdog, from a thread of its own, sees each stall, times
it to within a tenth of a second and brings what Home Assistant was
running (rules LOOP-03, LOOP-09, CAUSE-01). The check does as little as
it can: two clocks and a count.
"""

from __future__ import annotations

import asyncio
import bisect
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from homeassistant.core import CALLBACK_TYPE, CoreState, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .cause import UNKNOWN, Cause, Frame, name_cause
from .const import (
    CHECK_INTERVAL_SECONDS,
    LATENESS_RANGE_EDGES,
    LATENESS_RANGE_NAMES,
    LOGGER,
    SIGNAL_UPDATED,
    STALL_FLOOR_SECONDS,
    STALLS_KEPT_PER_DAY,
)
from .watchdog import LOOK_SECONDS, Watchdog

# How long after a late check the watchdog's report of the same stall
# is waited for, and how far apart the two may be and still be one
# stall: the watchdog reports a look or two after a stall ends
# (rule LOOP-03).
CHECK_STALL_SETTLE_SECONDS = 0.5


@dataclass(slots=True)
class Stall:
    """One stall: when it ended, how long it lasted, and its cause."""

    ended: datetime
    seconds: float
    during_start_up: bool
    cause: Cause = UNKNOWN
    seen_by: str = "watchdog"


@dataclass(slots=True)
class Tally:
    """Counts over a span of time: today, or since monitoring started."""

    checks: int = 0
    ranges: list[int] = field(default_factory=lambda: [0] * len(LATENESS_RANGE_NAMES))
    stalls: int = 0
    start_up_stalls: int = 0
    worst_seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        """Return the tally as plain data for the diagnostics download."""
        return {
            "checks": self.checks,
            "stalls": self.stalls,
            "start_up_stalls": self.start_up_stalls,
            "worst_stall_seconds": round(self.worst_seconds, 4),
            "lateness": dict(zip(LATENESS_RANGE_NAMES, self.ranges, strict=True)),
        }


class LoopWatch:
    """Watches how late Home Assistant's event loop runs, while on."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Hold the record; nothing runs until start is called."""
        self.hass = hass
        self.interval = CHECK_INTERVAL_SECONDS
        self.monitoring_since: datetime | None = None
        self.since_start = Tally()
        self.today = Tally()
        self.today_date: date | None = None
        self.today_stalls: list[Stall] = []
        self.last_stall: Stall | None = None
        self.cost_total_seconds = 0.0
        self.cost_longest_seconds = 0.0
        self.cost_checks = 0
        self._due = 0.0
        self._handle: asyncio.TimerHandle | None = None
        self._unsub_midnight: CALLBACK_TYPE | None = None
        self._unsub_own_cost: CALLBACK_TYPE | None = None
        self._own_cost_mark: tuple[float, float] | None = None
        self._last_watchdog_stall_at: float | None = None
        self._settling: set[asyncio.TimerHandle] = set()
        self.processor_seconds_per_hour: float | None = None
        self.watchdog = Watchdog(hass.loop, self._stall_ended)

    @property
    def monitoring(self) -> bool:
        """Whether the check is scheduled."""
        return self._handle is not None

    @callback
    def start(self) -> None:
        """Schedule the first check and listen for midnight (rule LOOP-01)."""
        if self.monitoring:
            return
        loop = self.hass.loop
        self.monitoring_since = dt_util.utcnow()
        self.since_start = Tally()
        self._start_today_if_new_day()
        self._due = loop.time() + self.interval
        self._handle = loop.call_at(self._due, self._check)
        self._unsub_midnight = async_track_time_change(
            self.hass, self._midnight, hour=0, minute=0, second=0
        )
        self.watchdog.start()
        self._own_cost_mark = (time.monotonic(), self.own_processor_seconds())
        # On the hour, every hour: the average over the hour, so the
        # sensor changes once an hour (rule LOOP-08).
        self._unsub_own_cost = async_track_time_change(
            self.hass, self._work_out_own_cost, minute=0, second=0
        )
        LOGGER.debug("Monitoring started, one check each %s s", self.interval)
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    @callback
    def stop(self) -> None:
        """Cancel the check and the midnight listener and tell the
        watchdog to stop: nothing is left scheduled, listening or
        running (rule LOOP-06)."""
        self.watchdog.stop()
        for handle in self._settling:
            handle.cancel()
        self._settling = set()
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        if self._unsub_midnight is not None:
            self._unsub_midnight()
            self._unsub_midnight = None
        if self._unsub_own_cost is not None:
            self._unsub_own_cost()
            self._unsub_own_cost = None
        self._own_cost_mark = None
        self.processor_seconds_per_hour = None
        self.monitoring_since = None
        LOGGER.debug("Monitoring stopped")
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    @callback
    def _check(self) -> None:
        """Measure how late this check ran, then schedule the next.

        The next check is due one interval after this one was due, so
        the schedule does not drift; a check that ran a whole interval
        late or more is not followed by catch-up checks (rule LOOP-01).
        """
        started = time.perf_counter()
        loop = self.hass.loop
        ran_at = loop.time()
        lateness = max(0.0, ran_at - self._due)
        self._count(lateness)
        self._due += self.interval
        if self._due <= ran_at:
            self._due = ran_at + self.interval
        self._handle = loop.call_at(self._due, self._check)
        spent = time.perf_counter() - started
        self.cost_checks += 1
        self.cost_total_seconds += spent
        if spent > self.cost_longest_seconds:
            self.cost_longest_seconds = spent

    @callback
    def _count(self, lateness: float) -> None:
        """Count a check in its range of lateness (rule LOOP-02). A check
        late by the floor or more is held up against the watchdog's
        stalls a moment later (rule LOOP-03)."""
        position = bisect.bisect_right(LATENESS_RANGE_EDGES, lateness)
        for tally in (self.since_start, self.today):
            tally.checks += 1
            tally.ranges[position] += 1
        if lateness >= STALL_FLOOR_SECONDS:
            ran_at = self.hass.loop.time()
            handle = self.hass.loop.call_later(CHECK_STALL_SETTLE_SECONDS, self._settle_late_check, ran_at, lateness)
            self._settling.add(handle)

    @callback
    def _settle_late_check(self, ran_at: float, lateness: float) -> None:
        """Record a late check as a stall when the watchdog reported none
        across it (rule LOOP-03).

        The watchdog reports a stall a look or two after it ends, and the
        check runs as it ends, so a watchdog stall reported within the
        settling time either side of the check is the same stall. One
        that is not was held where the watchdog could not look, or was
        two shorter stalls back to back, so its cause is unknown and its
        length is the check's lateness, a lower bound.
        """
        self._settling = {handle for handle in self._settling if not handle.cancelled() and handle.when() > self.hass.loop.time()}
        if not self.monitoring:
            return
        last = self._last_watchdog_stall_at
        if last is not None and abs(last - ran_at) <= CHECK_STALL_SETTLE_SECONDS:
            return
        self.record_stall(lateness, UNKNOWN, seen_by="check")

    @callback
    def _stall_ended(self, seconds: float, snapshots: list[list[Frame]]) -> None:
        """Take a stall from the watchdog, at or past the floor
        (rule LOOP-03). One that arrives after monitoring was switched
        off is dropped."""
        if seconds < STALL_FLOOR_SECONDS or not self.monitoring:
            return
        self._last_watchdog_stall_at = self.hass.loop.time()
        self.record_stall(seconds, name_cause(snapshots))

    @callback
    def record_stall(self, seconds: float, cause: Cause, seen_by: str = "watchdog") -> None:
        """Record one stall, kept apart while starting, and listed up to
        the day's limit (rules LOOP-04, LOOP-07)."""
        during_start_up = self.hass.state is not CoreState.running
        stall = Stall(dt_util.utcnow(), seconds, during_start_up, cause, seen_by)
        for tally in (self.since_start, self.today):
            if during_start_up:
                tally.start_up_stalls += 1
            else:
                tally.stalls += 1
                tally.worst_seconds = max(tally.worst_seconds, seconds)
        if len(self.today_stalls) < STALLS_KEPT_PER_DAY:
            self.today_stalls.append(stall)
        if not during_start_up:
            self.last_stall = stall
            async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    @callback
    def _midnight(self, now: datetime) -> None:
        """Start today's record again at local midnight (rule LOOP-05)."""
        self._start_today_if_new_day()
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    @callback
    def _start_today_if_new_day(self) -> None:
        """Clear today's record when the local date has moved on."""
        current = dt_util.now().date()
        if current == self.today_date:
            return
        self.today_date = current
        self.today = Tally()
        self.today_stalls = []
        self.last_stall = None

    def own_processor_seconds(self) -> float:
        """All the processor time Latency Sentinel has used since it was
        loaded: its checks on the event loop and its watchdog's thread."""
        return self.cost_total_seconds + self.watchdog.thread_cpu_seconds

    @callback
    def _work_out_own_cost(self, now: datetime | None = None) -> None:
        """Turn the processor time used since the last hour into seconds
        per hour: the average over the hour, or over the part of it
        monitoring was on (rule LOOP-08)."""
        wall, used = time.monotonic(), self.own_processor_seconds()
        if self._own_cost_mark is not None:
            elapsed = wall - self._own_cost_mark[0]
            if elapsed > 0:
                self.processor_seconds_per_hour = (used - self._own_cost_mark[1]) / elapsed * 3600
        self._own_cost_mark = (wall, used)
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    def check_delay_microseconds(self) -> tuple[float, float]:
        """The mean and the longest time one check held the event loop."""
        mean = self.cost_total_seconds / self.cost_checks if self.cost_checks else 0.0
        return round(mean * 1e6, 1), round(self.cost_longest_seconds * 1e6, 1)

    def cost(self) -> dict[str, Any]:
        """Return Latency Sentinel's own cost since it was loaded
        (rule LOOP-08)."""
        check_mean = self.cost_total_seconds / self.cost_checks if self.cost_checks else 0.0
        return {
            "counted_since": "Latency Sentinel was loaded",
            "check_on_event_loop": {
                "checks": self.cost_checks,
                "mean_microseconds": round(check_mean * 1e6, 2),
                "longest_microseconds": round(self.cost_longest_seconds * 1e6, 2),
                "total_milliseconds": round(self.cost_total_seconds * 1e3, 3),
            },
            "watchdog_thread": {
                "looks": self.watchdog.looks,
                "look_seconds": LOOK_SECONDS,
                "processor_milliseconds": round(self.watchdog.thread_cpu_seconds * 1e3, 3),
            },
            "processor_seconds_per_hour": (
                round(self.processor_seconds_per_hour, 3) if self.processor_seconds_per_hour is not None else None
            ),
            "processor_seconds_per_minute": (
                round(self.processor_seconds_per_hour / 60, 4) if self.processor_seconds_per_hour is not None else None
            ),
        }
