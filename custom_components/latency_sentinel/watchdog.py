# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/watchdog.py, Version: 0.0.3 (2026-12-03)

"""The watchdog: a thread that sees each stall, times it and names it.

Home Assistant's event loop runs one callback at a time, and each runs
inside asyncio's own `Handle._run`. Each 0.1 seconds the thread looks
at which callback the loop thread is running. The same callback seen at
two looks in a row has held the loop for at least a tenth of a second:
a stall. When it is no longer seen, the stall is over, and the looks
bound its start and its end to within one look each (rule LOOP-09).
While it lasts, the thread keeps snapshots of what the loop is running,
so the stall can name its cause (rule CAUSE-01).

Some code holds the whole of Python, not only the loop: one long call
into compiled code, or Python clearing out memory. Then the watchdog
cannot look either, and wakes late. A look that comes late is that kind
of stall; the thread takes its snapshot the moment it wakes, while the
code that held Python is most likely still running (rule LOOP-10).

The thread asks nothing of the loop. Waking the loop ten times a second
cost several times more than looking, and the loop is what Latency
Sentinel must not load; the loop hears from the thread only when a
stall has ended.
"""

from __future__ import annotations

import asyncio
import gc
import sys
import threading
import time
from collections.abc import Callable
from types import FrameType

from .cause import Frame, take_snapshot
from .const import LOGGER

# One look each 0.1 seconds (rule LOOP-09).
LOOK_SECONDS = 0.1

# Snapshots: the first at the second sighting of a stall, then one each
# second while it lasts, up to five (rule CAUSE-01).
SNAPSHOT_EVERY_SECONDS = 1.0
SNAPSHOTS_PER_STALL = 5

THREAD_NAME = "latency_sentinel_watchdog"

# A look this late means the whole of Python was held: the thread could
# not run at all (rule LOOP-10).
HELD_LOOK_SECONDS = 0.25

# How asyncio names the frames that run one callback on the loop; a
# test checks these against the Python each harness runs.
LOOP_STEP_FUNCTION = "_run_once"
CALLBACK_FUNCTION = "_run"
CALLBACK_FILE_END = ("asyncio/events.py", "asyncio\\events.py")


def running_callback(frame: FrameType | None) -> FrameType | None:
    """Return the frame of the callback the loop is running, or None
    when the loop is idle or cannot be read.

    Walks out from the innermost frame to the loop's own step; the frame
    just inside that step is either the callback's `Handle._run` or the
    wait for the next event.
    """
    inner: FrameType | None = None
    while frame is not None:
        if frame.f_code.co_name == LOOP_STEP_FUNCTION:
            if (
                inner is not None
                and inner.f_code.co_name == CALLBACK_FUNCTION
                and inner.f_code.co_filename.endswith(CALLBACK_FILE_END)
            ):
                return inner
            return None
        inner = frame
        frame = frame.f_back
    return None


class Watchdog:
    """Looks at the event loop thread from a thread of its own."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        on_stall: Callable[[float, list[list[Frame]]], None],
        on_held: Callable[[float, list[Frame], bool], None] | None = None,
    ) -> None:
        """Hold the loop and what to call on it when a stall has ended:
        the stall's length and the snapshots taken while it lasted. And
        what to call when the whole of Python was held: its length, the
        snapshot taken on waking, and whether Python cleared out its
        oldest memory meanwhile."""
        self._loop = loop
        self._on_stall = on_stall
        self._on_held = on_held
        self._thread: threading.Thread | None = None
        self._stopping: list[bool] = [True]
        self._loop_thread_id = 0
        self.looks = 0
        self.thread_cpu_seconds = 0.0

    @property
    def running(self) -> bool:
        """Whether the thread is alive and has not been told to stop."""
        return self._thread is not None and self._thread.is_alive() and not self._stopping[0]

    def start(self) -> None:
        """Start the thread. Called on the event loop, whose thread is
        the one it looks at."""
        if self.running:
            return
        self._loop_thread_id = threading.get_ident()
        self._stopping = [False]
        # A new thread's own clock starts at zero; the total carries on.
        self._thread = threading.Thread(
            target=self._run, args=(self._stopping, self.thread_cpu_seconds), name=THREAD_NAME, daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Tell the thread to stop; it ends at its next look.

        The thread is never joined here: waiting for it on the event
        loop would be a stall of Latency Sentinel's own making
        (rule LOOP-06).
        """
        self._stopping[0] = True
        self._thread = None

    def _run(self, stopping: list[bool], cpu_before: float) -> None:
        """Look each tenth of a second; report each stall as it ends."""
        thread_id = self._loop_thread_id
        held: FrameType | None = None
        first_seen = last_seen = previous_look = before_first = time.monotonic()
        sightings = 0
        snapshots: list[list[Frame]] = []
        next_snapshot = 0.0
        oldest_cleared = _oldest_memory_cleared()
        pending_hold: tuple[float, list[Frame], bool, FrameType | None] | None = None
        while not stopping[0]:
            time.sleep(LOOK_SECONDS)
            now = time.monotonic()
            loop_frame = sys._current_frames().get(thread_id)
            callback = running_callback(loop_frame)
            if pending_hold is not None:
                # Reported a look later: if the same callback is still
                # running, it is an ordinary stall and is reported as one.
                if pending_hold[3] is None or callback is not pending_hold[3]:
                    if not self._report_held(*pending_hold[:3]):
                        return
                pending_hold = None
            gap = now - previous_look
            # A hold inside a callback still running, or inside one
            # already timed as a stall, is part of that stall and is
            # timed when it ends; only a hold no stall will cover is
            # recorded on its own (rule LOOP-10).
            inside_a_stall = held is not None and (callback is held or sightings >= 2)
            if gap >= HELD_LOOK_SECONDS and self._on_held is not None and not inside_a_stall:
                cleared = _oldest_memory_cleared()
                # The hold began after the last look and ended as this
                # one woke; the middle of what it can have been is within
                # one look (rule LOOP-10).
                pending_hold = (gap - LOOK_SECONDS / 2, take_snapshot(thread_id), cleared > oldest_cleared, callback)
            if callback is not None and callback is held:
                sightings += 1
                last_seen = now
                if len(snapshots) < SNAPSHOTS_PER_STALL and now >= next_snapshot:
                    snapshots.append(take_snapshot(thread_id))
                    next_snapshot = now + SNAPSHOT_EVERY_SECONDS
            else:
                if sightings >= 2:
                    # Started between the look before the first sighting
                    # and the first; ended between the last sighting and
                    # this look. The middle of both is within one look.
                    shortest = last_seen - first_seen
                    longest = now - before_first
                    if not self._report((shortest + longest) / 2, snapshots):
                        return
                held = callback
                before_first = previous_look
                # A callback first seen as a hold of all of Python ends
                # was running before the hold began, so within a look of
                # the last look (rule LOOP-10).
                first_seen = previous_look + LOOK_SECONDS if gap >= HELD_LOOK_SECONDS else now
                sightings = 1 if callback is not None else 0
                snapshots = []
                next_snapshot = 0.0
            del loop_frame, callback
            # Read at each look, so a clearing counts only when it fell
            # between the look before a hold and the look after it.
            oldest_cleared = _oldest_memory_cleared()
            previous_look = now
            self.looks += 1
            self.thread_cpu_seconds = cpu_before + time.thread_time()
        LOGGER.debug("Watchdog thread ended")

    def _report_held(self, seconds: float, snapshot: list[Frame], memory_cleared: bool) -> bool:
        """Hand a hold of the whole of Python to the loop."""
        if self._on_held is None:
            return True
        try:
            self._loop.call_soon_threadsafe(self._on_held, seconds, snapshot, memory_cleared)
        except RuntimeError:
            return False
        return True

    def _report(self, seconds: float, snapshots: list[list[Frame]]) -> bool:
        """Hand a stall to the loop; False once the loop has closed."""
        try:
            self._loop.call_soon_threadsafe(self._on_stall, seconds, snapshots)
        except RuntimeError:
            return False
        return True


def _oldest_memory_cleared() -> int:
    """How many times Python has cleared out its oldest memory
    (rule CAUSE-07)."""
    return int(gc.get_stats()[-1]["collections"])

