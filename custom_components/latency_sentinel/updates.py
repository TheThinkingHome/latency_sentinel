# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/updates.py, Version: 0.0.7 (2026-12-15)

"""Integrations' updates that are slow or fail (rule LOOP-15).

Many integrations ask a device or a service for new data on a timer.
Home Assistant runs each ask in one of two places: an integration's
shared fetcher refreshing, or one polled entity updating. Latency
Sentinel puts a stopwatch around both places while monitoring is on:
the time when an update starts and when it ends, and whether it failed.
It changes nothing an update does. The stopwatch's own bookkeeping never
raises: a fault in it is dropped, so it cannot stop another
integration's update.

An update is listed when it failed or timed out, or took longer than
its own interval (10 seconds or more when it has none). A source that keeps failing,
or keeps being slow, is told once when it starts and once when it is
well again, with how many times between.
"""

from __future__ import annotations

import contextlib
import functools
import inspect
import re
import time
import weakref
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from statistics import median
from typing import Any

from homeassistant.util import dt as dt_util

# An update with no interval of its own is slow from this long: Home
# Assistant's own warning point for a polled entity (rule LOOP-15). One
# with an interval is slow only when it took longer than it.
SLOW_SECONDS = 10.0
# A source's usual time is the middle of its last updates, once it has
# had enough of them, as an automation's normal is (rule AUTO-05).
USUAL_OF = 30
USUAL_AFTER = 10
# The two places an update runs, as Home Assistant names them.
FETCHER_PLACE = ("homeassistant.helpers.update_coordinator", "DataUpdateCoordinator", "_async_refresh")
ENTITY_PLACE = ("homeassistant.helpers.entity", "Entity", "async_device_update")
# Command Line runs each entity's command on its own timer rather than
# Home Assistant's polling, so its updates are timed where that timer
# lands, once Command Line is loaded (rule LOOP-15).
OWN_TIMER_INTEGRATION = "command_line"
OWN_TIMER_PLACES = tuple(
    (f"homeassistant.components.command_line.{platform}", class_name, "_update_entity_state")
    for platform, class_name in (
        ("sensor", "CommandSensor"), ("binary_sensor", "CommandBinarySensor"),
        ("cover", "CommandCover"), ("switch", "CommandSwitch"),
    )
)
# The happenings kept (rule LOOP-15).
FAILING = "updates_failing"
WORKING = "updates_working"
SLOW = "updates_slow"
USUAL_PACE = "updates_usual_pace"
KINDS = (FAILING, WORKING, SLOW, USUAL_PACE)
# How a failure is told.
TIMED_OUT = "timed_out"
FAILED = "failed"

_DOMAIN_IN_MODULE = re.compile(r"^(?:homeassistant\.components|custom_components)\.([^.]+)")


def domain_of_module(module: str | None) -> str | None:
    """The integration a module belongs to, from its dotted name."""
    match = _DOMAIN_IN_MODULE.match(module or "")
    return match.group(1) if match else None


@dataclass(slots=True)
class UpdateDay:
    """One integration's updates on one day (rule LOOP-15)."""

    local_date: str
    integration: str
    updates: int = 0
    failures: int = 0
    slow: int = 0
    longest_seconds: float = 0.0
    total_seconds: float = 0.0
    usual_seconds: float | None = None


@dataclass(slots=True)
class _Source:
    """One fetcher or one polled entity: its integration, its own name
    when it is an entity, its last times, and whether it is failing or
    slow now."""

    integration: str
    name: str
    times: deque[float] = field(default_factory=lambda: deque(maxlen=USUAL_OF))
    failing_since: datetime | None = None
    failures: int = 0
    slow_count: int = 0
    slow_longest: float = 0.0

    @property
    def usual(self) -> float | None:
        return median(self.times) if len(self.times) >= USUAL_AFTER else None


class UpdateWatch:
    """Times each update while installed, keeps each integration's counts
    for the day, and tells a source failing or slow once (rule LOOP-15).
    Everything runs on the event loop, where Home Assistant runs both
    places."""

    def __init__(self, on_line: Callable[[str, str, str], None]) -> None:
        self.on_line = on_line
        self.fetchers = False
        self.entities = False
        # How many of Command Line's own-timer places are timed.
        self.own_timers = 0
        self._originals: dict[str, Any] = {}
        self._sources: weakref.WeakKeyDictionary[Any, _Source] = weakref.WeakKeyDictionary()
        self.today: dict[str, UpdateDay] = {}
        self.today_date: str = dt_util.now().date().isoformat()
        self.finished: list[UpdateDay] = []
        self.unreadable: list[str] = []
        # The fetchers and polled entities updating now, so a command sent
        # to an entity meanwhile can say so (rule LOOP-16).
        self.running: set[int] = set()

    # ------------------------------------------------------- the stopwatch

    def install(self) -> None:
        """Put the stopwatch around both places; a place that is not as
        expected is left alone and named in `unreadable`, to be said once
        in the log (rule LOOP-15)."""
        self.unreadable = []
        self.fetchers = self._wrap(FETCHER_PLACE, self._timed_fetch)
        self.entities = self._wrap(ENTITY_PLACE, self._timed_entity_update)

    def uninstall(self) -> None:
        """Take the stopwatch away: each place is given back as it was,
        unless something else has replaced it since."""
        for key, (owner, name, original, ours) in list(self._originals.items()):
            if owner.__dict__.get(name) is ours:
                setattr(owner, name, original)
            del self._originals[key]
        self.fetchers = self.entities = False
        self.own_timers = 0
        self.running.clear()

    def install_own_timers(self) -> None:
        """Put the stopwatch where Command Line's own timer lands, once it
        is loaded; a place not as expected is left alone, since Command
        Line's own code may change between releases (rule LOOP-15)."""
        for place in OWN_TIMER_PLACES:
            if f"{place[1]}.{place[2]}" not in self._originals and self._wrap(
                place, self._timed_own_update, quiet=True
            ):
                self.own_timers += 1

    def _wrap(self, place: tuple[str, str, str], make: Callable[[Any], Any], quiet: bool = False) -> bool:
        module_name, class_name, name = place
        try:
            module = __import__(module_name, fromlist=[class_name])
            owner = getattr(module, class_name)
            original = owner.__dict__[name]
        except (ImportError, AttributeError, KeyError):
            if not quiet:
                self.unreadable.append(f"{class_name}.{name}")
            return False
        if not inspect.iscoroutinefunction(original):
            if not quiet:
                self.unreadable.append(f"{class_name}.{name}")
            return False
        ours = functools.wraps(original)(make(original))
        setattr(owner, name, ours)
        self._originals[f"{class_name}.{name}"] = (owner, name, original, ours)
        return True

    def _timed_fetch(self, original: Any) -> Any:
        watch = self

        async def timed(coordinator: Any, *args: Any, **kwargs: Any) -> Any:
            started = time.monotonic()
            watch.running.add(id(coordinator))
            try:
                return await original(coordinator, *args, **kwargs)
            finally:
                watch.running.discard(id(coordinator))
                with contextlib.suppress(Exception):
                    watch._fetched(coordinator, time.monotonic() - started, args, kwargs)

        return timed

    def _timed_entity_update(self, original: Any) -> Any:
        watch = self

        async def timed(entity: Any, *args: Any, **kwargs: Any) -> Any:
            if not entity.should_poll:
                return await original(entity, *args, **kwargs)
            started = time.monotonic()
            failed = False
            watch.running.add(id(entity))
            try:
                return await original(entity, *args, **kwargs)
            except Exception:
                failed = True
                raise
            finally:
                watch.running.discard(id(entity))
                with contextlib.suppress(Exception):
                    watch._entity_updated(entity, time.monotonic() - started, failed)

        return timed

    def _timed_own_update(self, original: Any) -> Any:
        watch = self

        async def timed(entity: Any, *args: Any, **kwargs: Any) -> Any:
            started = time.monotonic()
            failed = False
            watch.running.add(id(entity))
            try:
                return await original(entity, *args, **kwargs)
            except Exception:
                failed = True
                raise
            finally:
                watch.running.discard(id(entity))
                with contextlib.suppress(Exception):
                    interval = getattr(entity, "_scan_interval", None)
                    watch._entity_updated(
                        entity, time.monotonic() - started, failed,
                        interval.total_seconds() if interval is not None else None, own_timer=True,
                    )

        return timed

    def updating(self, entity: Any) -> bool:
        """Whether this entity's own update, or its fetcher's, is running
        now (rule LOOP-16)."""
        running = self.running
        return id(entity) in running or id(getattr(entity, "coordinator", None)) in running

    # --------------------------------------------------- each update, read

    def _fetched(self, coordinator: Any, seconds: float, args: tuple, kwargs: dict) -> None:
        """A fetcher's refresh has ended. A first fetch while its
        integration sets up is left out: a failure there is told as the
        integration failing to load (rule EVT-02)."""
        log_failures = kwargs.get("log_failures", args[0] if args else True)
        if not log_failures or getattr(coordinator, "_shutdown_requested", False):
            return
        hass = coordinator.hass
        if hass.is_stopping:
            return
        source = self._sources.get(coordinator)
        if source is None:
            entry = getattr(coordinator, "config_entry", None)
            integration = (
                getattr(entry, "domain", None)
                or domain_of_module(type(coordinator).__module__)
                or domain_of_module(getattr(getattr(coordinator, "update_method", None), "__module__", None))
                or "unknown"
            )
            source = self._sources[coordinator] = _Source(integration, "")
        failed = None
        if not coordinator.last_update_success:
            error = coordinator.last_exception
            failed = TIMED_OUT if isinstance(error, TimeoutError) or "Timeout" in type(error).__name__ else FAILED
        interval = coordinator.update_interval
        self._judge(source, seconds, failed, interval.total_seconds() if interval else None)

    def _entity_updated(
        self, entity: Any, seconds: float, failed: bool, interval_seconds: float | None = None, own_timer: bool = False
    ) -> None:
        """A polled entity's update has ended, or one on its own timer."""
        if not own_timer and not (hasattr(entity, "async_update") or hasattr(entity, "update")):
            return
        source = self._sources.get(entity)
        if source is None:
            platform = getattr(entity, "platform", None)
            integration = getattr(platform, "platform_name", None) or domain_of_module(type(entity).__module__)
            source = self._sources[entity] = _Source(integration or "unknown", entity.entity_id or "")
        if not own_timer:
            interval = getattr(getattr(entity, "platform", None), "scan_interval", None)
            interval_seconds = interval.total_seconds() if interval else None
        self._judge(source, seconds, FAILED if failed else None, interval_seconds)

    def _judge(self, source: _Source, seconds: float, failed: str | None, interval: float | None) -> None:
        """Count one update, and tell a source starting or ending a time
        of failing or of being slow, once each (rule LOOP-15). The day
        turns at midnight (new_day), not here: this runs for every update."""
        day = self.today.get(source.integration)
        if day is None:
            day = self.today[source.integration] = UpdateDay(self.today_date, source.integration)
        day.updates += 1
        day.total_seconds += seconds
        day.longest_seconds = max(day.longest_seconds, seconds)
        usual = source.usual
        if failed:
            day.failures += 1
            if source.failing_since is None:
                source.failing_since = dt_util.utcnow()
                source.failures = 0
                self.on_line(FAILING, source.integration, f"{source.name}|{failed}")
            source.failures += 1
            return
        if source.failing_since is not None:
            lasted = (dt_util.utcnow() - source.failing_since).total_seconds()
            self.on_line(WORKING, source.integration, f"{source.name}|{source.failures}|{round(lasted * 1000)}")
            source.failing_since = None
        slow = seconds > interval if interval is not None else seconds >= SLOW_SECONDS
        if slow:
            day.slow += 1
            if source.slow_count == 0:
                self.on_line(
                    SLOW, source.integration,
                    f"{source.name}|{round(seconds * 1000)}|{round(interval * 1000) if interval else ''}"
                    f"|{round(usual * 1000) if usual is not None else ''}",
                )
            source.slow_count += 1
            source.slow_longest = max(source.slow_longest, seconds)
        elif source.slow_count:
            self.on_line(
                USUAL_PACE, source.integration,
                f"{source.name}|{source.slow_count}|{round(source.slow_longest * 1000)}",
            )
            source.slow_count = 0
            source.slow_longest = 0.0
        source.times.append(seconds)

    # ------------------------------------------------------------ the day

    def _roll_day(self) -> None:
        today = dt_util.now().date().isoformat()
        if today != self.today_date:
            self.finished.extend(self.today.values())
            self.today = {}
            self.today_date = today

    def new_day(self) -> None:
        """At midnight: yesterday's counts wait to be written."""
        self._roll_day()

    def restore(self, days: list[UpdateDay]) -> None:
        """Today's counts read back after a restart (rule STOR-08)."""
        for day in days:
            if day.local_date == self.today_date:
                self.today[day.integration] = day

    def _set_usual(self) -> None:
        """Each integration's usual time today: the middle of its sources'
        last updates, worked out when asked for, not at each update."""
        times: dict[str, list[float]] = {}
        for source in list(self._sources.values()):
            times.setdefault(source.integration, []).extend(source.times)
        for integration, day in self.today.items():
            seen = times.get(integration, [])
            if len(seen) >= USUAL_AFTER:
                day.usual_seconds = median(seen)

    def snapshot(self) -> list[UpdateDay]:
        """Every day's counts still to be written: yesterday's, if not yet
        written, and today's so far."""
        self._roll_day()
        self._set_usual()
        return [*self.finished, *self.today.values()]

    def written(self, finished: int) -> None:
        """The first `finished` of yesterday's are in the file."""
        del self.finished[:finished]

    def as_dicts(self) -> dict[str, dict[str, Any]]:
        """Today's counts for the diagnostics download, slowest first."""
        self._set_usual()
        days = sorted(self.today.values(), key=lambda d: -d.longest_seconds)
        return {
            day.integration: {
                "updates": day.updates,
                "failures": day.failures,
                "slow": day.slow,
                "usual_seconds": round(day.usual_seconds, 3) if day.usual_seconds is not None else None,
                "longest_seconds": round(day.longest_seconds, 3),
            }
            for day in days
        }


def update_day_from_row(row: tuple) -> UpdateDay:
    """One row of the file's update days."""
    local_date, integration, updates, failures, slow, longest, total, usual = row
    return UpdateDay(local_date, integration, updates, failures, slow, longest, total, usual)

