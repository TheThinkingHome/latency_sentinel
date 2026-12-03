# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/watchdog.py, Version: 0.0.1 (2026-12-01)

"""The watchdog: a thread that sees each stall, times it and names it.

Home Assistant's event loop runs one callback at a time, and each runs
inside asyncio's own `Handle._run`. Each 0.1 seconds the thread looks
at which callback the loop thread is running. The same callback seen at
two looks in a row has held the loop for at least a tenth of a second:
a stall. When it is no longer seen, the stall is over, and the looks
bound its start and its end to within one look each (rule LOOP-09).
While it lasts, the thread keeps snapshots of what the loop is running,
so the stall can name its cause (rule CAUSE-01).

The thread asks nothing of the loop. Waking the loop ten times a second
cost several times more than looking, and the loop is what Latency
Sentinel must not load; the loop hears from the thread only when a
stall has ended.
"""

from __future__ import annotations

import asyncio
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
    ) -> None:
        """Hold the loop and what to call on it when a stall has ended:
        the stall's length and the snapshots taken while it lasted."""
        self._loop = loop
        self._on_stall = on_stall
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
        while not stopping[0]:
            time.sleep(LOOK_SECONDS)
            now = time.monotonic()
            loop_frame = sys._current_frames().get(thread_id)
            callback = running_callback(loop_frame)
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
                first_seen = now
                sightings = 1 if callback is not None else 0
                snapshots = []
                next_snapshot = 0.0
            del loop_frame, callback
            previous_look = now
            self.looks += 1
            self.thread_cpu_seconds = cpu_before + time.thread_time()
        LOGGER.debug("Watchdog thread ended")

    def _report(self, seconds: float, snapshots: list[list[Frame]]) -> bool:
        """Hand a stall to the loop; False once the loop has closed."""
        try:
            self._loop.call_soon_threadsafe(self._on_stall, seconds, snapshots)
        except RuntimeError:
            return False
        return True
