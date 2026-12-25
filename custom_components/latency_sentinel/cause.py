# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/cause.py, Version: 0.1.1 (2026-12-25)

"""What Home Assistant was running when it stalled.

A snapshot is the event loop thread's stack at one moment, innermost
first, kept as file, line and function names only (rule CAUSE-04), and
the one name it reads beyond them: the entity or service call the held
code was working on (rule CAUSE-09). The cause is the integration whose
code is innermost in it, and the library when a library's code is
innermost (rule CAUSE-02).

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
from collections.abc import Iterable
from typing import Any

from homeassistant.core import ServiceCall
from homeassistant.helpers.entity import Entity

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
    # The entity or service call the held code was working on, as
    # "entity:<entity_id>" or "service:<domain>.<service>"; None when
    # none was found (rule CAUSE-09).
    working_on: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """Return the cause as plain data, unknown said as unknown
        (rule CAUSE-05)."""
        return {
            "integration": self.integration or "unknown",
            "library": self.library,
            "where": list(self.where),
            "snapshots": self.snapshots,
            "working_on": self.working_on,
            "why": why_of(self.where, self.integration),
        }


UNKNOWN = Cause(None, None, (), 0)

# Code on another thread held all of Python while the event loop was
# waiting for work: no code of the loop's is to blame (rule CAUSE-06).
ANOTHER_THREAD = Cause("another_thread", None, ("held by code outside the event loop, which was waiting",), 0)

# All of Home Assistant stood still, using next to no processor time: no
# code of its own was working (rule CAUSE-06).
PAUSED = Cause("paused", None, (
    "Home Assistant's program used no processor time: the machine gave it none, or code held Python while it waited",
), 0)


# The line of a garbage collection that took most of a stall, and whose
# code it came upon (rule CAUSE-08).
CAME_UPON = re.compile(r"Python garbage collection: .+ s, during (\S+)$")


def memory_cleared(seconds: float, generation: int) -> Cause:
    """Python's garbage collection holds every thread, the loop's included;
    no integration's code is running then (rule CAUSE-07). Its name says
    it all, so it carries no library."""
    return Cause("python", None, (f"Python garbage collection: generation {generation}, {seconds:.3f} s",), 0)


# A stall is the collection's when garbage was collected for at least this
# share of it (rule CAUSE-08).
COLLECTION_SHARE = 0.5


def mostly_collection(cause: Cause, stall_seconds: float, collected: float, generation: int) -> Cause:
    """The cause of a stall with garbage collected inside it. Most of the
    stall: the collection, whose line says whose code it came upon, with
    that code's lines kept after it. Less: the code that was running
    (rule CAUSE-08)."""
    if collected < stall_seconds * COLLECTION_SHARE:
        return cause
    said = memory_cleared(collected, generation)
    during = f", during {cause.integration}" if cause.integration else ""
    where = (f"{said.where[0]}{during}", *cause.where)
    return Cause(said.integration, None, where, cause.snapshots, cause.working_on)


def came_upon(where: Iterable[str]) -> str | None:
    """Whose code was running when the garbage collection that a stall is
    named for came, from the collection's line; None when it does not say
    (rule CAUSE-08)."""
    for line in where:
        if match := CAME_UPON.match(line):
            return match.group(1)
    return None


def take_snapshot(thread_id: int) -> list[Frame]:
    """Read one thread's stack, innermost first, names only.

    Run from the watchdog's own thread, while the event loop is stuck.
    It reads the code objects' names and line numbers and nothing else:
    no source lines, no values (rule CAUSE-04).
    """
    return snapshot_of(sys._current_frames().get(thread_id), working=True)


# A snapshot carries what the held code was working on as one more line
# at its outer end, in this file's name, taken out again when the cause
# is named (rule CAUSE-09).
WORKING_ON = "<working on>"
# The names a frame keeps the entity or the service call under.
ENTITY_NAMES = ("self", "entity")
CALL_NAMES = ("call", "service", "service_call")


def snapshot_of(frame: Any, working: bool = False) -> list[Frame]:
    """A stack from its innermost frame, names only (rule CAUSE-04); with
    `working`, the entity or service call it was working on after it
    (rule CAUSE-09)."""
    frames: list[Frame] = []
    first = frame
    while frame is not None and len(frames) < SNAPSHOT_DEPTH:
        code = frame.f_code
        frames.append((code.co_filename, frame.f_lineno or 0, code.co_name))
        frame = frame.f_back
    if working and (subject := working_on(first)) is not None:
        frames.append((WORKING_ON, 0, subject))
    return frames


def working_on(frame: Any) -> str | None:
    """The entity or service call the innermost frame that holds one was
    working on (rule CAUSE-09): an entity by its entity ID, a service call
    by its domain and service. Only an integration's own frames are read,
    and only those names: never the service's data, a command or any
    other value. Read from the watchdog's thread while the loop is held;
    anything unexpected is passed over."""
    depth = 0
    while frame is not None and depth < SNAPSHOT_DEPTH:
        depth += 1
        code = frame.f_code
        # Only an integration's own code is read; its file is under a
        # components folder, which a test of the name alone tells apart.
        if "components" not in code.co_filename:
            frame = frame.f_back
            continue
        names = code.co_varnames
        try:
            for name in ENTITY_NAMES:
                if name in names:
                    found = frame.f_locals.get(name)
                    if isinstance(found, Entity) and isinstance(entity_id := found.entity_id, str):
                        return f"entity:{entity_id}"
            for name in CALL_NAMES:
                if name in names:
                    call = frame.f_locals.get(name)
                    if isinstance(call, ServiceCall):
                        return f"service:{call.domain}.{call.service}"
        except Exception:  # noqa: BLE001 - a frame that cannot be read names nothing
            return None
        frame = frame.f_back
    return None


def short_path(filename: str) -> str:
    """Name a file from its package, never its full path."""
    match = SHORT_PATH.search(filename)
    return match.group(1).replace("\\", "/") if match else filename.replace("\\", "/").rsplit("/", 1)[-1]


# Home Assistant's own name for its core, used when the code that held
# the loop is Home Assistant's but belongs to no integration.
CORE = "homeassistant"


# Latency Sentinel's own stopwatches around another integration's update
# or command, and around the steps of a stall's outline. They only time
# the work they wrap, so a stall inside one is never Latency Sentinel's
# (rules CAUSE-02, CAUSE-11).
OWN_WRAPPER_FILES = re.compile(r"[/\\]latency_sentinel[/\\](?:updates|commands|outline)\.py$")
OWN_WRAPPER_FUNCTIONS = frozenset({"timed", "__await__"})


def own_wrapper(frame: Frame) -> bool:
    """Whether a frame is one of Latency Sentinel's stopwatches."""
    return frame[2] in OWN_WRAPPER_FUNCTIONS and bool(OWN_WRAPPER_FILES.search(frame[0]))


def integration_of(frames: list[Frame]) -> str | None:
    """The integration whose code is innermost in a snapshot, or
    Home Assistant's core when only its own code is there (rules
    CAUSE-02, CAUSE-03). Latency Sentinel's stopwatches are passed over."""
    frames = [frame for frame in frames if not own_wrapper(frame)]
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


# Why a stall happened, in plain words, read from where Home Assistant
# was held: the first of these, in this order, that any line names
# (rule CAUSE-10). Matched on the short paths and function names the
# stall keeps, never on values.
WHY: tuple[tuple[str, re.Pattern[str]], ...] = (
    # A pile-up names whose work waited, each line "owner: N waiting".
    ("many things waiting at once", re.compile(r": \d+ waiting$")),
    ("starting a process", re.compile(r"(?:^|/)subprocess\.py:")),
    ("rendering a template", re.compile(r"site-packages/jinja2/|homeassistant/helpers/template|^<template>")),
    ("reading the data it received", re.compile(
        r"site-packages/(?:geojson|aio_geojson_client|xmltodict|lxml|bs4|feedparser|yaml|ruamel|defusedxml"
        r"|simplejson|untangle|icalendar|ical)/|(?:^|/)decoder\.py:\d+ in (?:raw_)?decode|(?:^|/)ElementTree\.py:"
    )),
    ("calculating", re.compile(r"site-packages/(?:numpy|pandas|scipy|haversine|shapely|astral|skyfield)/")),
    ("waiting on the network", re.compile(
        r"(?:^|/)(?:ssl|socket)\.py:|site-packages/(?:requests|urllib3|httpx|httpcore|paho)/"
    )),
    ("reading or writing a file", re.compile(
        r"(?:^|/)(?:pathlib|_local|shutil|os|genericpath|tempfile)\.py:| in (?:open|read_text|write_text|read_bytes"
        r"|write_bytes|scandir|listdir|stat)$"
    )),
    ("using a database", re.compile(r"site-packages/sqlalchemy/(?!event/registry)|(?:^|/)sqlite3/")),
    ("writing to the log", re.compile(r" in (?:emit|callHandlers|handle)$|(?:^|/)handlers\.py:")),
    ("saving its data", re.compile(r"homeassistant/helpers/storage\.py:|(?:^|/)store\.py:\d+ in | in _?(?:async_)?save\w*$")),
    ("sending updates to open dashboards", re.compile(r"homeassistant/components/websocket_api/")),
    ("loading code", re.compile(r"^<frozen importlib|(?:^|/)importlib/")),
)


def why_of(where: Iterable[str], integration: str | None = None) -> str | None:
    """Why a stall happened, in plain words, or None when its lines do
    not say (rule CAUSE-10)."""
    if integration == "python":
        # The cause's name already says it (rule CAUSE-07).
        return None
    lines = list(where)
    for words, pattern in WHY:
        if any(pattern.search(line) for line in lines):
            return words
    return None


def name_cause(snapshots: list[list[Frame]]) -> Cause:
    """Name the cause of a stall from its snapshots.

    The integration seen most often across the snapshots is named; where
    and the library come from the first snapshot, taken closest to the
    start of the stall (rule CAUSE-02). No snapshot, or none showing an
    integration, is said as unknown (rule CAUSE-05).
    """
    working = Counter(
        frame[2] for snapshot in snapshots for frame in snapshot[-1:] if frame[0] == WORKING_ON
    )
    snapshots = [[frame for frame in snapshot if frame[0] != WORKING_ON] for snapshot in snapshots]
    snapshots = [snapshot for snapshot in snapshots if snapshot]
    if not snapshots:
        return UNKNOWN
    seen = Counter(name for name in (integration_of(s) for s in snapshots) if name)
    integration = seen.most_common(1)[0][0] if seen else None
    first = snapshots[0]
    kept = list(first[:WHERE_LINES])
    # The named integration's own line nearest the event loop says what
    # it was doing; kept after the innermost five when it is not among
    # them (rule CAUSE-02).
    doing = own_outermost(first, integration)
    if doing is not None and doing not in kept:
        kept.append(doing)
    where = tuple(f"{short_path(filename)}:{line} in {function}" for filename, line, function in kept)
    # The entity or service call seen most often across the snapshots
    # (rule CAUSE-09).
    subject = working.most_common(1)[0][0] if working else None
    return Cause(integration, library_of(first), where, len(snapshots), subject)


def own_outermost(frames: list[Frame], integration: str | None) -> Frame | None:
    """The integration's own line nearest the event loop in a snapshot,
    the job it was running (rule CAUSE-02). None for Home Assistant's
    core, or when none of its lines is there."""
    if not integration or integration == CORE:
        return None
    found = None
    for frame in frames:
        match = INTEGRATION_PATH.search(frame[0])
        if match and match.group(1) == integration:
            found = frame
    return found


# How a pile-up is recorded as seen (rule LOOP-12).
SEEN_BY_QUEUE = "queue"
# How a wait for a worker thread is recorded as seen (rule LOOP-13).
SEEN_BY_WORKERS = "workers"
# Named for many sources when no one integration has this share of the
# work counted (rules LOOP-12, LOOP-13).
MANY = "many"
OWNER_SHARE = 0.5
# The owners of the waiting work named for a pile-up, most first.
OWNERS_NAMED = 3
# The rest of the work counted, from every other owner together, so the
# list adds up (rule LOOP-12).
OTHERS = "others"
# How deep a waiting task's chain of awaits is read for its owner.
OWNER_DEPTH = 20


# Owners that are not integrations: work whose code is a library's, and
# Python's own event loop keeping its books (rule LOOP-12).
LIBRARY_OWNER = "library:"
EVENT_LOOP = "event_loop"
FINISHED_WORK = "finished_work"
# How many of a waiting piece of work's arguments are read for its owner.
ARGUMENTS_READ = 3
ASYNCIO_PATH = re.compile(r"[/\\]asyncio[/\\][^/\\]+\.py$")


def _task_frames(task: object) -> list[Frame]:
    """The code a task runs, innermost first: the chain of what it is
    awaiting, or its own coroutine once it has finished."""
    frames: list[Frame] = []
    coro = task.get_coro()  # type: ignore[attr-defined]
    while coro is not None and len(frames) < OWNER_DEPTH:
        code = getattr(coro, "cr_code", None) or getattr(coro, "gi_code", None) or getattr(coro, "ag_code", None)
        if code is None:
            break
        frames.append((code.co_filename, 0, code.co_name))
        coro = getattr(coro, "cr_await", None) or getattr(coro, "gi_yieldfrom", None)
    return frames[::-1]


def owner_frames(work: object) -> list[Frame]:
    """The code a waiting piece of work will run, innermost first, names
    only (rule CAUSE-04): the function itself, or for a task the chain of
    what it is awaiting, so the task is named for the integration whose
    code it runs, not for asyncio's."""
    while isinstance(work, functools.partial):
        work = work.func
    target = getattr(work, "__self__", None)
    if isinstance(target, asyncio.Future) and hasattr(target, "get_coro"):
        return _task_frames(target)
    function = getattr(work, "__func__", work)
    code = getattr(function, "__code__", None) or getattr(getattr(type(function), "__call__", None), "__code__", None)
    return [(code.co_filename, 0, code.co_name)] if code is not None else []


def _frames_behind(value: object) -> list[list[Frame]]:
    """Whom a piece of Python's own work is for: a task handed to it, or
    the tasks waiting on a result handed to it. Clearing up after a
    finished task, passing back a worker thread's result and gathering
    results are Python's helpers working for a task (rule LOOP-12)."""
    if not isinstance(value, asyncio.Future):
        return []
    if hasattr(value, "get_coro"):
        return [_task_frames(value)]
    behind = []
    for waiting, _context in list(getattr(value, "_callbacks", None) or [])[:ARGUMENTS_READ]:
        target = getattr(waiting, "__self__", None)
        if isinstance(target, asyncio.Future) and hasattr(target, "get_coro"):
            behind.append(_task_frames(target))
    return behind


def owner_of(handle: object) -> str:
    """Whose a waiting piece of work is: the integration whose code it
    will run, or that of the task Python's helper is working for; else
    the library whose code it is; else Python's own event loop when only
    asyncio's code can be read; else not known (rules LOOP-12, CAUSE-05)."""
    try:
        work = getattr(handle, "_callback", None)
        arguments = tuple(getattr(handle, "_args", None) or ())
        while isinstance(work, functools.partial):
            arguments = tuple(work.args) + arguments
            work = work.func
        candidates = [owner_frames(work)]
        for argument in arguments[:ARGUMENTS_READ]:
            candidates.extend(_frames_behind(argument))
    except Exception:  # noqa: BLE001 - a piece of work changing as it is read is not known, never a failure
        return "unknown"
    places = [[_place(filename) for filename, _line, _function in frames] for frames in candidates]
    for found in places:
        integration = next((place[0] for place in found if place[0]), None)
        if integration:
            return integration
        if any(place[1] for place in found):
            return CORE
    for found in places:
        for _integration, core, library, _asyncio in found:
            if core:
                break
            if library:
                return LIBRARY_OWNER + library
    read = [place for found in places for place in found]
    if read and all(place[3] for place in read):
        return EVENT_LOOP
    if not read and any(_finished(argument) for argument in arguments[:ARGUMENTS_READ]):
        return FINISHED_WORK
    return "unknown"


def _finished(value: object) -> bool:
    """Clearing up after finished work whose code can no longer be read:
    a worker thread's result, or a task that finished without waiting,
    whose code Python lets go of at once, being taken off Home
    Assistant's list of running work (rule LOOP-12)."""
    return isinstance(value, asyncio.Future) and value.done()


@functools.lru_cache(maxsize=2048)
def _place(filename: str) -> tuple[str | None, bool, str | None, bool]:
    """Where a file's code is, read once for each file: the integration
    it is part of, whether it is Home Assistant's own, the library it is
    part of, and whether it is asyncio's (rules CAUSE-02, LOOP-12)."""
    match = INTEGRATION_PATH.search(filename)
    library = LIBRARY_PATH.search(filename)
    return (
        match.group(1) if match else None,
        short_path(filename).startswith(f"{CORE}/"),
        library.group(1) if library else None,
        bool(ASYNCIO_PATH.search(filename)),
    )


def integration_of_file(filename: str) -> str | None:
    """The integration a file's code is part of, or None (rule CAUSE-02)."""
    return _place(filename)[0]


def owners_of(waiting: list[object]) -> list[tuple[str, int]]:
    """Whose work is waiting: each owner and how many pieces of work are
    its, most first. Read from the watchdog's thread (rule LOOP-12)."""
    return Counter(owner_of(handle) for handle in waiting).most_common()


def _named(owners: list[tuple[str, int]]) -> str | None:
    """The integration a pile-up or a wait for the workers is named for:
    one with at least half of the work counted, or many sources; None
    when nothing was counted or none of it could be read (rules LOOP-12,
    LOOP-13)."""
    counted = sum(count for _owner, count in owners)
    if not counted or all(owner == "unknown" for owner, _count in owners):
        return None
    for owner, count in owners:
        if owner in ("unknown", EVENT_LOOP, FINISHED_WORK) or owner.startswith(LIBRARY_OWNER):
            continue
        if count >= counted * OWNER_SHARE:
            return owner
    return MANY


def _with_the_rest(owners: list[tuple[str, int]]) -> list[tuple[str, int]]:
    """The owners named, then the rest together. With no one left over
    the rest is said as none, which tells the list from an older stall's,
    kept with no such line (rule LOOP-12)."""
    if len(owners) < OWNERS_NAMED:
        return owners
    return [*owners[:OWNERS_NAMED], (OTHERS, sum(count for _owner, count in owners[OWNERS_NAMED:]))]


def piled_up(owners: list[tuple[str, int]]) -> Cause:
    """The cause of a pile-up: the integration with at least half of the
    work waiting, or many sources, and each owner named with its count
    (rule LOOP-12)."""
    where = tuple(f"{owner}: {count} waiting" for owner, count in _with_the_rest(owners))
    return Cause(_named(owners), None, where, 0)


def owner_of_stack(frame: Any) -> str:
    """Whose job a worker thread is running, from its innermost frame:
    the integration whose code it is, else Home Assistant's own, else
    the innermost library, else not known (rule LOOP-13). Each file's
    place is read once and kept, so 64 busy workers are read in well
    under a millisecond."""
    core = False
    library = None
    depth = 0
    while frame is not None and depth < SNAPSHOT_DEPTH:
        integration, in_core, in_library, _asyncio = _place(frame.f_code.co_filename)
        if integration:
            return integration
        if in_core:
            core = True
        elif in_library and library is None and not core:
            library = in_library
        frame = frame.f_back
        depth += 1
    if core:
        return CORE
    return LIBRARY_OWNER + library if library else "unknown"


def workers_busy(owners: list[tuple[str, int]]) -> Cause:
    """The cause of a wait for a worker thread: the integration with at
    least half of the busy workers, or many sources, and each owner
    named with how many workers its jobs held (rule LOOP-13)."""
    where = tuple(f"{owner}: {count} busy" for owner, count in _with_the_rest(owners))
    return Cause(_named(owners), None, where, 0)
