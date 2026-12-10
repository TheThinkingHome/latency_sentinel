# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/workers.py, Version: 0.0.6 (2026-12-09)

"""Waits for a worker thread (rule LOOP-13).

Home Assistant runs slow jobs, such as reading a file or a library that
blocks, on a pool of worker threads, so that the event loop is not held
by them. When every worker is busy, a new job waits in line for one, and
the integration that asked for it runs late, while Home Assistant still
responds. The watchdog's thread reads, at each look, how many jobs are
waiting. Jobs found waiting at two looks or more, with every worker
busy, are a wait for the workers, timed as a stall is, and named for
whose jobs held the busy workers. The waiting jobs themselves cannot be
named: Python keeps them where they can only be counted.
"""

from __future__ import annotations

import sys
from collections import Counter
from typing import Any

from .cause import owner_of_stack

# Where asyncio keeps the pool Home Assistant gives the loop for its
# jobs; None until a pool is given (rule LOOP-13).
POOL_ATTRIBUTE = "_default_executor"
# The parts of Python's thread pool read: the line of waiting jobs, the
# workers, and how many workers it may have.
POOL_PARTS = ("_work_queue", "_threads", "_max_workers")

# A wait for the workers that has ended: its length in seconds, the most
# jobs seen waiting, and whose jobs held the busy workers, most first.
type WorkersBusy = tuple[float, int, list[tuple[str, int]]]


def readable(pool: Any) -> bool:
    """Whether a pool can be watched: its line can be counted and its
    workers listed (rule LOOP-13)."""
    return all(hasattr(pool, part) for part in POOL_PARTS) and hasattr(pool._work_queue, "qsize")


def busy_owners(pool: Any) -> list[tuple[str, int]]:
    """Whose job each busy worker is running, counted, most first: read
    from each worker's stack, names only (rule CAUSE-04)."""
    idents = [thread.ident for thread in list(pool._threads)]
    frames = sys._current_frames()
    return Counter(owner_of_stack(frames[ident]) for ident in idents if ident in frames).most_common()


class WorkerWatch:
    """Watches the line of jobs waiting for a worker thread, from the
    watchdog's thread (rule LOOP-13).

    A look reads the line's length and the number of workers, 0.01
    millionths of a second on the build machine. While jobs wait with
    every worker busy the wait goes on; it ends at the first look that
    finds the line empty, and is timed as a stall is, to within a look
    at each end. Whose jobs held the workers is read when the wait is
    first seen, and again whenever the line has doubled since.
    """

    def __init__(self, pool: Any) -> None:
        """Hold the pool; nothing is waited on yet."""
        self.pool = pool
        self._clear()

    def _clear(self) -> None:
        self.sightings = 0
        self.before_first = self.first_seen = self.last_seen = 0.0
        self.peak = 0
        self.owners: list[tuple[str, int]] = []
        self.owners_read_at = 0
        self.covered = False

    def look(self, now: float, previous_look: float, held_all: bool) -> WorkersBusy | None:
        """One look at the line: a wait for the workers that has just
        ended, or None."""
        pool = self.pool
        try:
            waiting = pool._work_queue.qsize()
            full = len(pool._threads) >= pool._max_workers
        except (AttributeError, RuntimeError, TypeError):
            return None
        if waiting and full:
            if not self.sightings:
                self.before_first, self.first_seen = previous_look, now
            self.sightings += 1
            self.last_seen = now
            self.peak = max(self.peak, waiting)
            # While all of Python is held no worker runs either; that
            # hold is recorded as itself (rule LOOP-10).
            self.covered = self.covered or held_all
            if self.sightings >= 2 and not self.covered and waiting >= 2 * self.owners_read_at:
                try:
                    self.owners = busy_owners(pool)
                except RuntimeError:
                    pass
                self.owners_read_at = waiting
            return None
        ended: WorkersBusy | None = None
        if self.sightings >= 2 and not self.covered:
            shortest = self.last_seen - self.first_seen
            longest = now - self.before_first
            ended = ((shortest + longest) / 2, self.peak, self.owners)
        if self.sightings:
            self._clear()
        return ended
