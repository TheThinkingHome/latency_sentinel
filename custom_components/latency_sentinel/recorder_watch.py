# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/recorder_watch.py, Version: 0.0.6 (2026-12-10)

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
"""

from __future__ import annotations

import time
from collections import deque
from typing import Any

# A wait for the recorder of this long or longer is told (rule LOOP-14):
# the recorder's own write cycle is five seconds.
BEHIND_SECONDS = 5.0
# At most this many markers wait in the line at once; past it, none is
# added until some have arrived (rule LOOP-14).
MARKERS_AT_MOST = 1000
# The recorder's parts read: the number of writes waiting, how a task is
# added, and the two causes that can be named.
RECORDER_PARTS = ("backlog", "queue_task")
BACKUP = "backup"
UPGRADE = "upgrade"

# A time behind that has ended: how far behind history fell at most, in
# seconds; how long writes waited, in seconds; the most writes seen
# waiting; and what was holding the database, or "".
type RecorderBehind = tuple[float, float, int, str]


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


class RecorderWatch:
    """Watches the recorder's line from the watchdog's thread (rule
    LOOP-14). A look with nothing waiting reads the line's length and no
    more."""

    def __init__(self, instance: Any, marker: type) -> None:
        self.instance = instance
        self.marker = marker
        self.arrived: deque = deque()
        self.in_line = 0
        self._clear()

    def _clear(self) -> None:
        self.started = 0.0
        self.last_waiting = 0.0
        self.behind = 0.0
        self.peak = 0
        self.cause = ""
        self.going = False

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
            self.behind = max(self.behind, reached - sent)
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
                instance.queue_task(self.marker(time.monotonic(), self.arrived))
                self.in_line += 1
            return None
        if not self.going or self.in_line:
            # Still waiting for markers already in the line to arrive.
            return None
        ended: RecorderBehind | None = None
        if self.behind >= BEHIND_SECONDS:
            ended = (self.behind, self.last_waiting - self.started, self.peak, self.cause)
        self._clear()
        return ended
