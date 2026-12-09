# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/cause.py, Version: 0.0.6 (2026-12-09)

"""What Home Assistant was running when it stalled.

A snapshot is the event loop thread's stack at one moment, innermost
first, kept as file, line and function names only (rule CAUSE-04). The
cause is the integration whose code is innermost in it, and the
library when a library's code is innermost (rule CAUSE-02).

A pile-up is named differently: no one piece of work held the loop, so
the cause is whose work was waiting its turn, read from what each
waiting piece of work will run (rule LOOP-12).
"""

from __future__ import annotations

import asyncio
import functools
import re
import sys
from collections import Counter
from dataclasses import dataclass
from typing import Any

# The deepest a snapshot goes; a stack deeper than this is cut off at
# its outer end, which holds only the event loop's own machinery.
SNAPSHOT_DEPTH = 80

# The innermost lines of a snapshot that are kept to say where.
WHERE_LINES = 5

INTEGRATION_PATH = re.compile(r"(?:^|[/\\])(?:custom_components|homeassistant[/\\]components)[/\\]([^/\\]+)[/\\]")
LIBRARY_PATH = re.compile(r"[/\\](?:site|dist)-packages[/\\]([^/\\]+)")
# The last package folder in a path, so Home Assistant installed at
# /usr/src/homeassistant/homeassistant/ is named from the inner one.
SHORT_PATH = re.compile(r"^.*?(?:^|[/\\])((?:custom_components|homeassistant|(?:site|dist)-packages)[/\\](?:(?!custom_components[/\\]|homeassistant[/\\]|(?:site|dist)-packages[/\\]).)*)$")

type Frame = tuple[str, int, str]


@dataclass(slots=True, frozen=True)
class Cause:
    """What was running: the integration, the library, and where."""

    integration: str | None
    library: str | None
    where: tuple[str, ...]
    snapshots: int

    def as_dict(self) -> dict[str, Any]:
        """Return the cause as plain data, unknown said as unknown
        (rule CAUSE-05)."""
        return {
            "integration": self.integration or "unknown",
            "library": self.library,
            "where": list(self.where),
            "snapshots": self.snapshots,
        }


UNKNOWN = Cause(None, None, (), 0)

# Code on another thread held all of Python while the event loop was
# waiting for work: no code of the loop's is to blame (rule CAUSE-06).
ANOTHER_THREAD = Cause("another_thread", None, ("held by code outside the event loop, which was waiting",), 0)


def memory_cleared(seconds: float, generation: int) -> Cause:
    """Python clearing out memory holds every thread, the loop's included;
    no integration's code is running then (rule CAUSE-07)."""
    return Cause("python", "gc", (f"Python clearing out memory: generation {generation}, {seconds:.3f} s",), 0)


def take_snapshot(thread_id: int) -> list[Frame]:
    """Read one thread's stack, innermost first, names only.

    Run from the watchdog's own thread, while the event loop is stuck.
    It reads the code objects' names and line numbers and nothing else:
    no source lines, no values (rule CAUSE-04).
    """
    return snapshot_of(sys._current_frames().get(thread_id))


def snapshot_of(frame: Any) -> list[Frame]:
    """A stack from its innermost frame, names only (rule CAUSE-04)."""
    frames: list[Frame] = []
    while frame is not None and len(frames) < SNAPSHOT_DEPTH:
        code = frame.f_code
        frames.append((code.co_filename, frame.f_lineno or 0, code.co_name))
        frame = frame.f_back
    return frames


def short_path(filename: str) -> str:
    """Name a file from its package, never its full path."""
    match = SHORT_PATH.search(filename)
    return match.group(1).replace("\\", "/") if match else filename.replace("\\", "/").rsplit("/", 1)[-1]


# Home Assistant's own name for its core, used when the code that held
# the loop is Home Assistant's but belongs to no integration.
CORE = "homeassistant"


def integration_of(frames: list[Frame]) -> str | None:
    """The integration whose code is innermost in a snapshot, or
    Home Assistant's core when only its own code is there (rules
    CAUSE-02, CAUSE-03)."""
    for filename, _line, _function in frames:
        match = INTEGRATION_PATH.search(filename)
        if match:
            return match.group(1)
    for filename, _line, _function in frames:
        if short_path(filename).startswith(f"{CORE}/"):
            return CORE
    return None


def library_of(frames: list[Frame]) -> str | None:
    """The innermost library in a snapshot, when a library's code ran
    inside the integration's: walking out from the innermost line, the
    first library met before any integration's or Home Assistant's own
    code. Python's own lines, such as `<frozen abc>`, are passed over
    (rule CAUSE-02)."""
    for filename, _line, _function in frames:
        if INTEGRATION_PATH.search(filename) or short_path(filename).startswith(f"{CORE}/"):
            return None
        match = LIBRARY_PATH.search(filename)
        if match:
            return match.group(1)
    return None


def name_cause(snapshots: list[list[Frame]]) -> Cause:
    """Name the cause of a stall from its snapshots.

    The integration seen most often across the snapshots is named; where
    and the library come from the first snapshot, taken closest to the
    start of the stall (rule CAUSE-02). No snapshot, or none showing an
    integration, is said as unknown (rule CAUSE-05).
    """
    snapshots = [snapshot for snapshot in snapshots if snapshot]
    if not snapshots:
        return UNKNOWN
    seen = Counter(name for name in (integration_of(s) for s in snapshots) if name)
    integration = seen.most_common(1)[0][0] if seen else None
    first = snapshots[0]
    where = tuple(f"{short_path(filename)}:{line} in {function}" for filename, line, function in first[:WHERE_LINES])
    return Cause(integration, library_of(first), where, len(snapshots))


# How a pile-up is recorded as seen (rule LOOP-12).
SEEN_BY_QUEUE = "queue"
# The owners of the waiting work named for a pile-up, most first.
OWNERS_NAMED = 3
# How deep a waiting task's chain of awaits is read for its owner.
OWNER_DEPTH = 20


def owner_frames(work: object) -> list[Frame]:
    """The code a waiting piece of work will run, innermost first, names
    only (rule CAUSE-04): the function itself, or for a task the chain of
    what it is awaiting, so the task is named for the integration whose
    code it runs, not for asyncio's."""
    while isinstance(work, functools.partial):
        work = work.func
    target = getattr(work, "__self__", None)
    if isinstance(target, asyncio.Future) and hasattr(target, "get_coro"):
        frames: list[Frame] = []
        coro = target.get_coro()
        while coro is not None and len(frames) < OWNER_DEPTH:
            code = getattr(coro, "cr_code", None) or getattr(coro, "gi_code", None) or getattr(coro, "ag_code", None)
            if code is None:
                break
            frames.append((code.co_filename, 0, code.co_name))
            coro = getattr(coro, "cr_await", None) or getattr(coro, "gi_yieldfrom", None)
        return frames[::-1]
    function = getattr(work, "__func__", work)
    code = getattr(function, "__code__", None) or getattr(getattr(type(function), "__call__", None), "__code__", None)
    return [(code.co_filename, 0, code.co_name)] if code is not None else []


def owners_of(waiting: list[object]) -> list[tuple[str, int]]:
    """Whose work is waiting: each owner and how many pieces of work are
    its, most first. Read from the watchdog's thread; a piece of work
    that cannot be read is counted as not known (rules LOOP-12,
    CAUSE-05)."""
    seen: Counter[str] = Counter()
    for handle in waiting:
        try:
            frames = owner_frames(getattr(handle, "_callback", None))
        except Exception:  # noqa: BLE001 - a piece of work changing as it is read is not known, never a failure
            frames = []
        seen[integration_of(frames) or "unknown"] += 1
    return seen.most_common()


def piled_up(owners: list[tuple[str, int]]) -> Cause:
    """The cause of a pile-up: the owner with the most work waiting,
    when known, and each owner named with its count (rule LOOP-12)."""
    known = [owner for owner, _count in owners if owner != "unknown"]
    where = tuple(f"{owner}: {count} waiting" for owner, count in owners[:OWNERS_NAMED])
    return Cause(known[0] if known else None, None, where, 0)
