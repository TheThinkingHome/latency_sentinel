# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/recorder_watch.py, Version: 0.1.4 (2026-12-27)

"""The recorder falling behind (rule LOOP-14).

Home Assistant hands each state change and event to the recorder, which
writes them to the database on a thread of its own, one after another.
When they arrive faster than it writes, they wait in line, and history
and the logbook show nothing newer than what has been written. At each
look the watchdog's thread reads how many writes wait. While any wait,
it adds a marker to the back of the line at each look: a task that
writes nothing and notes when the recorder reached it. How long each
marker waited is exactly how far behind the recorder was then. While
writes wait, when one look ends and the next begins, the longest wait
of any marker is how far behind history fell.

What the recorder was doing is read from its thread's stack when the
oldest write still waiting has waited five seconds, and again each time
that wait doubles; the step seen most is told with the line.

What filled the line is counted too, from when the oldest write still
waiting has waited a second until the line is empty: each state change
and event is counted by its entity or its kind. Nothing is counted at
any other time.
"""

from __future__ import annotations

import sys
import time
from collections import Counter, deque
from typing import Any

from homeassistant.const import EVENT_STATE_CHANGED, MATCH_ALL
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .cause import integration_of_file

# A wait for the recorder of this long or longer is told (rule LOOP-14):
# the recorder's own write cycle is five seconds.
BEHIND_SECONDS = 5.0
# What fills the line is counted once the oldest write in it has waited
# this long (rule LOOP-14).
COUNTED_FROM_SECONDS = 1.0
# What filled the line is named only from this many writes counted, and
# only when it made at least this share of them.
NAMED_FROM_WRITES = 100
NAMED_SHARE = 0.5
# At most this many markers wait in the line at once; past it, none is
# added until some have arrived (rule LOOP-14).
MARKERS_AT_MOST = 1000
# The recorder's parts read: the number of writes waiting, how a task is
# added, and the two causes that can be named.
RECORDER_PARTS = ("backlog", "queue_task")
BACKUP = "backup"
UPGRADE = "upgrade"
STARTING = "starting"

# A time behind that has ended: how far behind history fell at most, in
# seconds; how long writes waited, in seconds; the most writes seen
# waiting; and what was holding the database, or "".
# waiting; what was holding the database, or ""; and the step the
# recorder was seen on most, or "".
type RecorderBehind = tuple[float, float, int, str, str]

RECORDER = "recorder"
# A step that is an integration's work, not the recorder's own: this
# prefix and the integration's domain.
INTEGRATION_STEP = "i:"
# A kind of event that filled the line: this prefix and its name.
EVENT_KIND = "e:"
# How deep the recorder's stack is read, past the database library's
# own frames.
STACK_DEPTH = 200
# The recorder's own steps, by the name of its code, kept as a short key
# and told in words on the dashboard (rule LOOP-14). The outermost one
# found on the recorder's stack is the step it is on.
STEPS: dict[str, str] = {
    "Recorder._commit_event_session_or_retry": "saving",
    "Recorder._commit_event_session": "saving",
    "CommitTask.run": "saving",
    "Recorder._process_one_event": "preparing",
    "Recorder._process_state_changed_event_into_session": "preparing",
    "Recorder._process_non_state_changed_event_into_session": "preparing",
    "Recorder._pre_process_startup_events": "preparing",
    "StatisticsTask.run": "statistics",
    "CompileMissingStatisticsTask.run": "statistics",
    "ImportStatisticsTask.run": "statistics",
    "AdjustStatisticsTask.run": "statistics",
    "ClearStatisticsTask.run": "statistics",
    "UpdateStatisticsMetadataTask.run": "statistics",
    "ChangeStatisticsUnitTask.run": "statistics",
    "PurgeTask.run": "purging",
    "PurgeEntitiesTask.run": "purging",
    "PerodicCleanupTask.run": "cleanup",
    "KeepAliveTask.run": "checking",
    "Recorder._wait_startup_or_shutdown": STARTING,
    "Recorder._setup_recorder": "connecting",
    "Recorder._setup_connection": "connecting",
    "Recorder._setup_run": "connecting",
    "Recorder._migrate_schema": UPGRADE,
    "Recorder._migrate_schema_live": UPGRADE,
    "Recorder._migrate_schema_offline": UPGRADE,
    "Recorder._migrate_data_offline": UPGRADE,
    "Recorder._lock_database": BACKUP,
}


def recorder_step(instance: Any) -> str:
    """The step the recorder's thread is on now: one of STEPS, else the
    integration whose work it runs, else "" (rule LOOP-14). Read from the
    watchdog's thread."""
    try:
        frame = sys._current_frames().get(instance.ident)
    except (AttributeError, RuntimeError):
        return ""
    step = ""
    other = ""
    depth = 0
    while frame is not None and depth < STACK_DEPTH:
        code = frame.f_code
        integration = integration_of_file(code.co_filename)
        if integration == RECORDER:
            step = STEPS.get(code.co_qualname, step)
        elif integration and not other:
            other = integration
        frame = frame.f_back
        depth += 1
    if step:
        return step
    return INTEGRATION_STEP + other if other else ""


def marker_class() -> type | None:
    """The recorder's own kind of task, for the marker to be one; None
    when the recorder cannot be imported."""
    try:
        from homeassistant.components.recorder.tasks import RecorderTask  # noqa: PLC0415
    except ImportError:
        return None

    class Marker(RecorderTask):  # type: ignore[misc,valid-type]
        """Notes when the recorder reaches it; writes nothing, and asks
        for no write before it (rule LOOP-14)."""

        commit_before = False

        def __init__(self, sent: float, arrived: deque) -> None:
            self.sent = sent
            self.arrived = arrived

        def run(self, instance: Any) -> None:
            self.arrived.append((self.sent, time.monotonic()))

    return Marker


def readable(instance: Any) -> bool:
    """Whether the recorder can be watched (rule LOOP-14)."""
    return all(hasattr(instance, part) for part in RECORDER_PARTS) and isinstance(instance.backlog, int)


def stopped(instance: Any) -> bool:
    """Whether the recorder has stopped recording: its thread has ended,
    or it stopped listening for changes when its line grew too long for
    the memory left (rule LOOP-14)."""
    try:
        if not instance.is_alive():
            return True
    except (AttributeError, RuntimeError):
        return False
    return hasattr(instance, "_event_listener") and instance._event_listener is None and hasattr(instance, "_queue_watcher") and instance._queue_watcher is None


class Writers:
    """Counts what hands the recorder its writes while it is behind (rule
    LOOP-14). Runs on the event loop; listens only between start and
    stop."""

    def __init__(self, hass: HomeAssistant, instance: Any) -> None:
        self.hass = hass
        self.instance = instance
        self.counts: Counter[str] = Counter()
        self._unsub: CALLBACK_TYPE | None = None

    @callback
    def start(self) -> None:
        if self._unsub is None:
            self.counts.clear()
            self._unsub = self.hass.bus.async_listen(MATCH_ALL, self._heard)

    @callback
    def stop(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        self.counts.clear()

    @callback
    def _heard(self, event: Event) -> None:
        if event.event_type == EVENT_STATE_CHANGED:
            self.counts[event.data["entity_id"]] += 1
        else:
            self.counts[f"{EVENT_KIND}{event.event_type}"] += 1

    def named(self) -> tuple[str, int, int] | None:
        """What made at least half of the writes counted, how many it
        made, and how many there were: an entity, a kind of event, or an
        integration whose entities did together. None when nothing did.
        What the user left out of the recorder never reached its line."""
        keeps = getattr(self.instance, "entity_filter", None)
        left_out = getattr(self.instance, "exclude_event_types", None) or ()
        kept = {
            key: count for key, count in self.counts.items()
            if (key[len(EVENT_KIND):] not in left_out if key.startswith(EVENT_KIND)
                else EVENT_STATE_CHANGED not in left_out and (keeps is None or keeps(key)))
        }
        total = sum(kept.values())
        if total < NAMED_FROM_WRITES:
            return None
        most = max(kept, key=lambda key: kept[key])
        if kept[most] >= total * NAMED_SHARE:
            return most, kept[most], total
        registry = er.async_get(self.hass)
        together: Counter[str] = Counter()
        for key, count in kept.items():
            entry = None if key.startswith(EVENT_KIND) else registry.async_get(key)
            if entry is not None:
                together[entry.platform] += count
        if together:
            domain, count = together.most_common(1)[0]
            if count >= total * NAMED_SHARE:
                return INTEGRATION_STEP + domain, count, total
        return None


class RecorderWatch:
    """Watches the recorder's line from the watchdog's thread (rule
    LOOP-14). A look with nothing waiting reads the line's length and no
    more."""

    def __init__(self, instance: Any, marker: type) -> None:
        self.instance = instance
        self.marker = marker
        self.arrived: deque = deque()
        # When each marker still in the line was sent, oldest first: the
        # recorder reaches them in that order.
        self.sent: deque[float] = deque()
        self.in_line = 0
        self._clear()

    def _clear(self) -> None:
        self.started = 0.0
        self.last_waiting = 0.0
        self.behind = 0.0
        self.peak = 0
        self.cause = ""
        self.going = False
        self.steps: Counter[str] = Counter()
        self.read_at = BEHIND_SECONDS
        # Whether what fills the line is to be counted now.
        self.counting = False

    def look(self, now: float, held_all: bool) -> RecorderBehind | None:
        """One look at the recorder's line: a time behind that has just
        ended, or None. `now` is time.monotonic()."""
        instance = self.instance
        try:
            waiting = instance.backlog
        except (AttributeError, RuntimeError):
            return None
        # Markers the recorder has reached since the last look.
        while self.arrived:
            sent, reached = self.arrived.popleft()
            self.in_line -= 1
            if self.sent:
                self.sent.popleft()
            self.behind = max(self.behind, reached - sent)
        self._read_step(now, held_all)
        if self.sent and not held_all and now - self.sent[0] >= COUNTED_FROM_SECONDS:
            self.counting = True
        if waiting:
            if not self.going:
                self.going = True
                self.started = now
            self.last_waiting = now
            self.peak = max(self.peak, waiting)
            if getattr(instance, "_database_lock_task", None) is not None:
                self.cause = BACKUP
            elif getattr(instance, "migration_in_progress", False) and not self.cause:
                self.cause = UPGRADE
            if self.in_line < MARKERS_AT_MOST and not held_all:
                sent = time.monotonic()
                instance.queue_task(self.marker(sent, self.arrived))
                self.sent.append(sent)
                self.in_line += 1
            return None
        if not self.going or self.in_line:
            # Still waiting for markers already in the line to arrive.
            return None
        ended: RecorderBehind | None = None
        if self.behind >= BEHIND_SECONDS:
            step = self.steps.most_common(1)[0][0] if self.steps else ""
            ended = (self.behind, self.last_waiting - self.started, self.peak, self.cause, step)
        self._clear()
        return ended

    def _read_step(self, now: float, held_all: bool) -> None:
        """Read what the recorder is doing once the oldest write still
        waiting has waited five seconds, and again each time that wait
        doubles (rule LOOP-14). Never while all of Python is held: the
        recorder is held too, by something else."""
        if held_all or not self.sent or now - self.sent[0] < self.read_at:
            return
        step = recorder_step(self.instance)
        if step:
            self.steps[step] += 1
        self.read_at *= 2
