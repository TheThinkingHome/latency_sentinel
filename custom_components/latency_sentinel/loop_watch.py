# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/loop_watch.py, Version: 0.0.1 (2026-12-01)

"""The once-a-second check of how late Home Assistant's event loop runs.

A check is due each second on a fixed schedule. When Home Assistant is
busy across the moment a check is due, the check runs late, and how
late it ran is the measure of the stall (rules LOOP-01, LOOP-02). The
check does as little as it can: it reads two clocks, counts the
lateness in its range, and only when the check was a stall does it
record anything more (rule LOOP-03).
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

from .const import (
    CHECK_INTERVAL_SECONDS,
    LATENESS_RANGE_EDGES,
    LATENESS_RANGE_NAMES,
    LOGGER,
    SIGNAL_UPDATED,
    STALL_FLOOR_SECONDS,
    STALLS_KEPT_PER_DAY,
)


@dataclass(slots=True)
class Stall:
    """One stall: when the check ran, and how late it was."""

    ended: datetime
    seconds: float
    during_start_up: bool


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
        LOGGER.debug("Monitoring started, one check each %s s", self.interval)
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    @callback
    def stop(self) -> None:
        """Cancel the check and the midnight listener: nothing is left
        scheduled or listening (rule LOOP-06)."""
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        if self._unsub_midnight is not None:
            self._unsub_midnight()
            self._unsub_midnight = None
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
        """Count a check in its range, and record it if it was a stall
        (rules LOOP-03, LOOP-04, LOOP-07)."""
        position = bisect.bisect_right(LATENESS_RANGE_EDGES, lateness)
        for tally in (self.since_start, self.today):
            tally.checks += 1
            tally.ranges[position] += 1
        if lateness < STALL_FLOOR_SECONDS:
            return
        during_start_up = self.hass.state is not CoreState.running
        stall = Stall(dt_util.utcnow(), lateness, during_start_up)
        for tally in (self.since_start, self.today):
            if during_start_up:
                tally.start_up_stalls += 1
            else:
                tally.stalls += 1
                tally.worst_seconds = max(tally.worst_seconds, lateness)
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

    def cost(self) -> dict[str, Any]:
        """Return Latency Sentinel's own cost per check (rule LOOP-08)."""
        mean = self.cost_total_seconds / self.cost_checks if self.cost_checks else 0.0
        return {
            "checks_measured": self.cost_checks,
            "mean_microseconds_per_check": round(mean * 1e6, 2),
            "longest_microseconds": round(self.cost_longest_seconds * 1e6, 2),
            "total_milliseconds": round(self.cost_total_seconds * 1e3, 3),
        }
