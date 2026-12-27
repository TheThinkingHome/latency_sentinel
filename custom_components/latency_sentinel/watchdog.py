# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/watchdog.py, Version: 0.1.4 (2026-12-27)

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
into compiled code, on the loop or on another thread, or Python clearing
out memory. Then the watchdog cannot look either, and wakes late. A look
that comes late is that kind of stall; the thread takes its snapshot the
moment it wakes, while the code that held Python is most likely still
running (rule LOOP-10). Python itself says when it clears out memory
and for how long, so such a stall is named for what it was
(rule CAUSE-07).

Work can also pile up: many short pieces of work, none long enough to
be a stall, queued faster than the loop runs them, so each new piece
waits its turn. At each look the thread reads how many pieces of work
are waiting and keeps an eye on the newest of them. Seen still waiting
at two looks or more while no one piece held the loop, it waited as long
as a stall does: a pile-up, timed the same way and named for whose work
was waiting (rule LOOP-12).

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
import weakref
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from types import FrameType
from typing import Any

from .cause import ANOTHER_THREAD, PAUSED, Cause, Frame, owners_of, snapshot_of, take_snapshot
from .const import ISSUES_URL, LOGGER
from .recorder_watch import RecorderWatch
from .recorder_watch import stopped as recorder_stopped
from .outline import HeldWork, hand_offs, turn_of
from .workers import POOL_ATTRIBUTE, WorkersBusy, WorkerWatch, readable

# While a callback seen at the last look may still be running, and the
# stall outline is sampled, the look's wait is cut into pieces this long,
# and the loop's stack is read at each (rules BUD-11, CAUSE-11).
SAMPLE_EVERY_SECONDS = 0.01
# At most this many samples a stall, a minute's worth; past it the rest
# is not sampled and is said as not attributed.
SAMPLES_MOST = 6000

# One look each 0.1 seconds, the finest look (rule LOOP-09). A stall
# seen at one look only is timed by the check and named by that look.
# The budget may coarsen the look; it never goes finer (rule BUD-04).
LOOK_SECONDS = 0.1

# Snapshots: the first at the second sighting of a stall, then one each
# second while it lasts, up to five (rule CAUSE-01).
SNAPSHOT_EVERY_SECONDS = 1.0
SNAPSHOTS_PER_STALL = 5

THREAD_NAME = "latency_sentinel_watchdog"

# A look skips reading every thread's position when the loop used less
# processor time than this since the last look, nothing was running at
# the last look, and the last full read was fewer than FULL_READ_EVERY
# looks ago. A loop held by a blocking call uses no processor time, so
# every third look reads in full whatever the clock says (rule LOOP-09).
IDLE_LOOP_CPU_SECONDS = 0.005
FULL_READ_EVERY = 3

# The callbacks seen at one look that are kept, the newest last.
SEEN_ONCE_KEPT = 8

# A look this late means the whole of Python was held: the thread could
# not run at all (rule LOOP-10). Two and a half looks, at any look.
HELD_LOOK_SECONDS = 0.25

# How asyncio names the frames that run one callback on the loop; a
# test checks these against the Python each harness runs.
LOOP_STEP_FUNCTION = "_run_once"
CALLBACK_FUNCTION = "_run"
CALLBACK_FILE_END = ("asyncio/events.py", "asyncio\\events.py")
# The loop waiting for work: its innermost frame is the selector's wait.
WAIT_FUNCTION = "select"
WAIT_FILE_END = ("selectors.py",)

# A hold during which the loop's own thread used less than this share of
# the time was another thread's (rule CAUSE-06).
LOOP_SHARE_OF_A_HOLD = 0.5
# A hold during which all of Home Assistant's program used less than this
# share of the time was no code's work (rule CAUSE-06).
PROGRAM_SHARE_OF_A_HOLD = 0.1
# How often the whole program's processor time is read while nothing is
# held (rule CAUSE-06).
PROGRAM_READ_EVERY_SECONDS = 0.5

# A clearing of memory this long is kept to name a hold (rule CAUSE-07).
CLEANUP_KEPT_SECONDS = 0.05
CLEANUPS_KEPT = 16
# A collection that let go of Python is held again when a look takes this
# many times as long as asked, and is waited for over this many looks
# that did not (rule LOOP-10).
LET_GO_LOOK_SHARE = 1.5
LET_GO_LOOKS = 2

# The waiting pieces of work read to name a pile-up's owners, from the
# front of the queue (rule LOOP-12).
OWNERS_READ = 200
# Where asyncio's event loop keeps the work waiting its turn; a test
# checks it against the Python each harness runs (rule LOOP-12).
# Whether the recorder has stopped is asked once every so many looks,
# about once a second (rule LOOP-14).
STOPPED_CHECK_LOOKS = 10
# On the budget's first step, the recorder and the worker threads are
# looked at on one look in this many while nothing waits (rule BUD-09).
QUIET_EVERY_LOOKS = 10
QUEUE_ATTRIBUTE = "_ready"
# Where asyncio keeps the piece of work of each open connection, which it
# puts in the queue again each time there is something to read or room to
# write, and how many of those found in the queue are remembered (rule
# LOOP-12).
SELECTOR_ATTRIBUTE = "_selector"
CONNECTIONS_REMEMBERED = 16

type PileUp = tuple[float, int, list[tuple[str, int]]]


@dataclass(frozen=True, slots=True)
class Sighting:
    """When a stall was seen, on the loop's clock: the last look before
    it, the first and last looks that saw it, and the look that found it
    gone. Between the first and the last it certainly held the loop."""

    before: float
    first: float
    last: float
    after: float

    @property
    def began(self) -> float:
        """Its start, to within half a look."""
        return (self.before + self.first) / 2

    @property
    def ended(self) -> float:
        """Its end, to within half a look."""
        return (self.last + self.after) / 2


def running_callback(frame: FrameType | None) -> FrameType | None:
    """Return the frame of the callback the loop is running, or None
    when the loop is idle or cannot be read.

    Walks out from the innermost frame to the loop's own step; the frame
    just inside that step is either the callback's `Handle._run` or the
    wait for the next event.
    """
    if frame is not None and is_waiting(frame):
        # The loop is idle: nothing to walk (rule LOOP-09).
        return None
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


def is_waiting(frame: FrameType) -> bool:
    """Whether the loop's innermost frame is its wait for the next event."""
    code = frame.f_code
    return code.co_name == WAIT_FUNCTION and code.co_filename.endswith(WAIT_FILE_END)


class CleanupClock:
    """Times each clearing of memory Python makes, from Python's own
    report of when one starts and stops, and keeps the long ones
    (rule CAUSE-07). Runs on whichever thread Python collects garbage from;
    it does only a clock reading at each end."""

    def __init__(self) -> None:
        """Nothing is timed until started."""
        self.long: deque[tuple[float, float, int]] = deque(maxlen=CLEANUPS_KEPT)
        self.count = 0
        self._began = 0.0
        self.running: tuple[float, int] | None = None
        self._installed = False
        # Told of each clearing on the event loop's own thread, for the
        # stall outline (rule CAUSE-11).
        self.loop_thread_id = 0
        self.on_loop: Callable[[float, float], None] | None = None

    def __call__(self, phase: str, info: dict) -> None:
        """Python's report: the start or the stop of one clearing. The
        clearing is known from its start, so the watchdog waking before
        the stop is written down still finds it (rule CAUSE-07)."""
        if phase == "start":
            self._began = time.monotonic()
            self.running = (self._began, int(info.get("generation", -1)))
            return
        ended = time.monotonic()
        self.count += 1
        if ended - self._began >= CLEANUP_KEPT_SECONDS:
            self.long.append((ended, ended - self._began, int(info.get("generation", -1))))
        self.running = None
        if self.on_loop is not None and threading.get_ident() == self.loop_thread_id:
            self.on_loop(self._began, ended)

    def start(self) -> None:
        """Ask Python for its reports."""
        if not self._installed:
            gc.callbacks.append(self)
            self._installed = True

    def stop(self) -> None:
        """Stop asking."""
        if self._installed:
            gc.callbacks.remove(self)
            self._installed = False
        self.running = None

    def inside(self, began: float, ended: float) -> tuple[float, int] | None:
        """How long the clearings kept ran within a stretch of time, all
        together, and the age of memory the longest cleared (rule
        CAUSE-08)."""
        total = 0.0
        longest: tuple[float, int] | None = None
        for start, end, generation in self._spans(ended):
            within = min(end, ended) - max(start, began)
            if within > 0:
                total += within
                if longest is None or within > longest[0]:
                    longest = (within, generation)
        return (total, longest[1]) if longest is not None else None

    def went_on_from(self, moment: float, now: float) -> float | None:
        """When the clearing going at a moment ended, or now if it is
        still going; None when none was (rule LOOP-10)."""
        for start, end, _generation in self._spans(now):
            if start <= moment < end:
                return min(end, now)
        return None

    def _spans(self, now: float) -> list[tuple[float, float, int]]:
        """Each clearing kept, from its start to its end; one still going,
        long enough so far, to now."""
        spans = [(end - seconds, end, generation) for end, seconds, generation in list(self.long)]
        running = self.running
        if (
            running is not None and now - running[0] >= CLEANUP_KEPT_SECONDS
            # Its end may just have been written down.
            and not (spans and spans[-1][1] >= running[0])
        ):
            spans.append((running[0], now, running[1]))
        return spans


class ProgramClock:
    """The processor time of all of Home Assistant's program, for telling
    a hold no code worked in (rule CAUSE-06).

    Asking for it adds up every thread, which on a house costs more than
    reading the loop's own clock. So it is read twice a second and when a
    hold is found, not at each look, and the work done between the last
    reading and the hold is taken off."""

    def __init__(self, now: float, loop_cpu: float | None) -> None:
        # What the threads other than the loop's work in a second.
        self._others = 0.0
        self._start_from(now, loop_cpu, time.process_time())

    def _start_from(self, now: float, loop_cpu: float | None, program: float) -> None:
        self.due = now + PROGRAM_READ_EVERY_SECONDS
        self._at, self._loop, self._program = now, loop_cpu, program

    def _worked(self, loop_cpu: float | None, program: float) -> float:
        """The threads other than the loop's, since the last reading."""
        loop = 0.0 if loop_cpu is None or self._loop is None else loop_cpu - self._loop
        return max(program - self._program - loop, 0.0)

    def read(self, now: float, loop_cpu: float | None) -> None:
        """A reading with nothing held, when it is due."""
        program = time.process_time()
        self._others = self._worked(loop_cpu, program) / max(now - self._at, 0.001)
        self._start_from(now, loop_cpu, program)

    def over(self, began: float, now: float, loop_before: float | None, loop_cpu: float | None) -> float:
        """What the program worked over a hold that began after a look."""
        program = time.process_time()
        # All of it since the last reading but the loop's own up to the
        # look before the hold, then the other threads' at their usual
        # rate. That is an estimate, so it never takes off more than half.
        since = self._worked(loop_before, program)
        worked = max(since - self._others * max(began - self._at, 0.0), since / 2)
        self._start_from(now, loop_cpu, program)
        return worked


def without_the_clock(snapshot: list[Frame]) -> list[Frame]:
    """A snapshot without the clearing clock's own line at its innermost
    end: the clock runs only as Python collects garbage, and is never the
    cause (rule CAUSE-07)."""
    code = CleanupClock.__call__.__code__
    start = 0
    while (
        start < len(snapshot)
        and snapshot[start][2] == code.co_name
        and snapshot[start][0] == code.co_filename
    ):
        start += 1
    return snapshot[start:] if start else snapshot


class Watchdog:
    """Looks at the event loop thread from a thread of its own."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        on_stall: Callable[..., None],
        on_held: Callable[[float, list[Frame], Cause | None, tuple[float, int] | None, float], None] | None = None,
        on_piled: Callable[[float, int, list[tuple[str, int]], float], None] | None = None,
        on_workers: Callable[[float, int, list[tuple[str, int]], float], None] | None = None,
    ) -> None:
        """Hold the loop and what to call on it when a stall has ended:
        the stall's length and the snapshots taken while it lasted. And
        what to call when the whole of Python was held: its length, the
        snapshot taken on waking, whether another thread held it, and
        any clearing of memory meanwhile."""
        self._loop = loop
        self._on_stall = on_stall
        self._on_held = on_held
        self._on_piled = on_piled
        self._on_workers = on_workers
        # The line of jobs waiting for a worker thread, None until the
        # loop has a pool or when it cannot be read (rule LOOP-13).
        self.workers: WorkerWatch | None = None
        self.workers_unreadable_said = False
        # The recorder's line, set by the loop once the recorder is found
        # (rule LOOP-14), with what to tell when it falls behind or stops.
        self.recorder: RecorderWatch | None = None
        # Told when what fills the recorder's line is to be counted, and
        # when no longer (rule LOOP-14).
        self.on_writers: Callable[[bool], None] | None = None
        self._writers_counted = False
        self.on_recorder_behind: Callable[..., None] | None = None
        self.on_recorder_stopped: Callable[[], None] | None = None
        self.recorder_stopped_said = False
        self._stopped_check_in = 0
        # Home Assistant's queue of work waiting its turn, None when it
        # cannot be read; then pile-ups are not watched (rule LOOP-12).
        self.queue: QueueWatch | None = None
        self.queue_unreadable_said = False
        self._thread: threading.Thread | None = None
        self._stopping: list[bool] = [True]
        self._loop_thread_id = 0
        self.looks = 0
        self.thread_cpu_seconds = 0.0
        # Where a look's time goes, in nanoseconds summed over all looks
        # (rule LOOP-11): reading every thread's position, walking the
        # loop's stack, reading the loop's processor clock, and the whole
        # of a look from waking to sleeping again; and how much later
        # than asked the thread woke, in seconds.
        self.look_parts = LookParts()
        self.cleanups = CleanupClock()
        # Whether a hold of all of Python is waiting to be told of, so a
        # check late in the middle of one waits for it (rule LOOP-10).
        self.hold_waiting = False
        # When the last look that has said all it found began, on the
        # loop's clock (rule LOOP-03).
        self.looked_at = 0.0
        # Callbacks seen at one look only: when, and what was running.
        # Too short for the watchdog to time; the check times them and
        # these name them (rule CAUSE-01).
        self.seen_once: deque[tuple[float, list[Frame]]] = deque(maxlen=SEEN_ONCE_KEPT)
        self._loop_cpu_clock: int | None = None
        # The look the budget asks for; None is the finest, LOOK_SECONDS.
        # Read by the thread at each look (rule BUD-04).
        self.look_seconds: float | None = None
        # Set by the budget: the recorder and the workers looked at once a
        # second while nothing waits (rule BUD-09).
        self.quieter = False
        # Set by the budget: a stall's stack sampled for its outline
        # (rules BUD-11, CAUSE-11).
        self.sampling = False

    @property
    def look(self) -> float:
        """The time between looks now, in seconds."""
        return self.look_seconds or LOOK_SECONDS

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
        self.cleanups.loop_thread_id = self._loop_thread_id
        try:
            self._loop_cpu_clock = time.pthread_getcpuclockid(self._loop_thread_id)
        except (AttributeError, OSError):
            # Not on this system: a hold is judged by whether the loop
            # was waiting for work instead (rule CAUSE-06).
            self._loop_cpu_clock = None
        self._stopping = [False]
        self.hold_waiting = False
        self.looked_at = 0.0
        self._writers_counted = False
        self.queue = None
        if self._on_piled is not None:
            ready = getattr(self._loop, QUEUE_ATTRIBUTE, None)
            if isinstance(ready, deque):
                self.queue = QueueWatch(ready, getattr(self._loop, SELECTOR_ATTRIBUTE, None))
            elif not self.queue_unreadable_said:
                self.queue_unreadable_said = True
                LOGGER.warning(
                    "Latency Sentinel could not read Home Assistant's queue of work waiting its turn, so work "
                    "piling up is not recorded; every other stall still is. Home Assistant may have changed how "
                    "its event loop keeps its work. Please report this at %s with your Home Assistant version.",
                    ISSUES_URL,
                )
        self.workers = None
        self._watch_workers()
        self.cleanups.start()
        # A new thread's own clock starts at zero; the total carries on.
        self._thread = threading.Thread(
            target=self._run, args=(self._stopping, self.thread_cpu_seconds), name=THREAD_NAME, daemon=True
        )
        self._thread.start()

    def _watch_workers(self) -> None:
        """Watch the loop's pool of worker threads once it has one (rule
        LOOP-13); said once in the log when it cannot be read."""
        if self._on_workers is None or self.workers is not None or self.workers_unreadable_said:
            return
        pool = getattr(self._loop, POOL_ATTRIBUTE, False)
        if pool is None:
            # No pool given yet; asked again at the next look.
            return
        if pool is not False and readable(pool):
            self.workers = WorkerWatch(pool)
            return
        self.workers_unreadable_said = True
        LOGGER.warning(
            "Latency Sentinel could not read the line of jobs waiting for Home Assistant's worker threads, so "
            "waits for the workers are not recorded; every other stall still is. Home Assistant or Python may "
            "have changed how the workers are kept. Please report this at %s with your Home Assistant version.",
            ISSUES_URL,
        )

    def stop(self) -> None:
        """Tell the thread to stop; it ends at its next look.

        The thread is never joined here: waiting for it on the event
        loop would be a stall of Latency Sentinel's own making
        (rule LOOP-06).
        """
        self._stopping[0] = True
        self._thread = None
        self.cleanups.stop()

    def _run(self, stopping: list[bool], cpu_before: float) -> None:
        """Look each tenth of a second, or as the budget asks; report
        each stall as it ends."""
        thread_id = self._loop_thread_id
        held: FrameType | None = None
        # asyncio's own handle for the callback held and the loop's turn, so
        # its steps can be told from other work's (rule CAUSE-11).
        work: HeldWork | None = None
        loop_clock = self._loop_cpu_clock
        loop_cpu = _thread_cpu(loop_clock)
        first_seen = last_seen = previous_look = before_first = time.monotonic()
        program = ProgramClock(previous_look, loop_cpu)
        sightings = 0
        snapshots: list[list[Frame]] = []
        first_snapshot: list[Frame] = []
        next_snapshot = 0.0
        pending_hold: tuple[float, list[Frame], Cause | None, tuple[float, int] | None, float, FrameType | None] | None = None
        parts = self.look_parts
        clock = time.perf_counter_ns
        since_full = 0
        last_full_look = last_full_look_before = previous_look
        skipped_before = False
        quiet_turn = 0
        workers_looked = previous_look
        # The end of the last garbage collection told of as a hold that
        # outlasted the look that found it.
        collected_until = 0.0
        let_go = 0
        samples: list[tuple[float, tuple[tuple[str, str | None], ...]]] = []
        while not stopping[0]:
            look = self.look
            held_after = HELD_LOOK_SECONDS * look / LOOK_SECONDS
            if self.sampling and held is not None and len(samples) < SAMPLES_MOST:
                self._sample(look, thread_id, held, samples)
            else:
                time.sleep(look)
            woke = clock()
            now = time.monotonic()
            gap = now - previous_look
            loop_cpu_before, loop_cpu = loop_cpu, _thread_cpu(loop_clock)
            if now >= program.due and gap < held_after:
                program.read(now, loop_cpu)
            clocked = clock()
            loop_worked = None if loop_cpu is None or loop_cpu_before is None else loop_cpu - loop_cpu_before
            idle = (
                loop_worked is not None
                and loop_worked < IDLE_LOOP_CPU_SECONDS
                and gap < held_after
                and held is None
                and pending_hold is None
                and since_full < FULL_READ_EVERY - 1
            )
            if idle:
                since_full += 1
                loop_frame = callback = None
                read = walked = clocked
            else:
                skipped_before = since_full > 0
                since_full = 0
                parts.full_looks += 1
                loop_frame = sys._current_frames().get(thread_id)
                read = clock()
                callback = running_callback(loop_frame)
                walked = clock()
            if pending_hold is not None:
                # Reported a look later: if the same callback is still
                # running, it is an ordinary stall and is reported as one.
                if pending_hold[5] is None or callback is not pending_hold[5]:
                    # A garbage collection can let go of Python for a
                    # moment, and the watchdog wakes in the middle of it.
                    # Held again within two looks, it is one stall; after
                    # longer, Home Assistant worked in between, and what
                    # is held next is its own stall (rule LOOP-10).
                    until = self.cleanups.went_on_from(pending_hold[4], now)
                    if until is not None and gap >= look * LET_GO_LOOK_SHARE:
                        length = pending_hold[0] + until - pending_hold[4]
                        pending_hold = (
                            length, *pending_hold[1:3], self.cleanups.inside(until - length, until), until, None,
                        )
                        collected_until = until
                        let_go = 0
                    else:
                        let_go += 1
                    if until is None or until < now or let_go >= LET_GO_LOOKS:
                        if not self._report_held(*pending_hold[:5]):
                            return
                        pending_hold = None
                else:
                    pending_hold = None
                    self.hold_waiting = False
            # A hold inside a callback still running, or inside one
            # already timed as a stall, is part of that stall and is
            # timed when it ends; only a hold no stall will cover is
            # recorded on its own (rule LOOP-10).
            inside_a_stall = held is not None and (callback is held or sightings >= 2)
            # What of the gap a hold already told of does not cover.
            uncovered = now - max(previous_look, collected_until)
            if (
                uncovered >= held_after and self._on_held is not None
                and not inside_a_stall and pending_hold is None
            ):
                # The hold began after the last look and ended as this
                # one woke; the middle of what it can have been is within
                # one look (rule LOOP-10).
                # The loop's own processor time over the hold says whose
                # code held Python (rule CAUSE-06).
                elsewhere = held_elsewhere(
                    uncovered, loop_worked, program.over(previous_look, now, loop_cpu_before, loop_cpu),
                    loop_frame is not None and is_waiting(loop_frame),
                )
                length = uncovered - look / 2
                cleanup = self.cleanups.inside(now - length, now)
                let_go = 0
                pending_hold = (length, without_the_clock(take_snapshot(thread_id)), elsewhere, cleanup, now, callback)
                self.hold_waiting = True
            if callback is not None and callback is held:
                sightings += 1
                last_seen = now
                if len(snapshots) < SNAPSHOTS_PER_STALL and now >= next_snapshot:
                    snapshots.append(without_the_clock(take_snapshot(thread_id)))
                    next_snapshot = now + SNAPSHOT_EVERY_SECONDS
            else:
                if sightings == 1 and first_snapshot:
                    self.seen_once.append((first_seen, first_snapshot))
                if sightings >= 2:
                    # Started between the look before the first sighting
                    # and the first; ended between the last sighting and
                    # this look. The middle of both is within one look.
                    sighting = Sighting(before_first, first_seen, last_seen, now)
                    # Garbage collection inside the stall is said
                    # beside it (rule CAUSE-08).
                    collected = self.cleanups.inside(before_first, now)
                    if not self._report(
                        sighting.ended - sighting.began, snapshots, collected,
                        samples or None, work, sighting,
                    ):
                        return
                held = callback
                handle = None if held is None else held.f_locals.get("self")
                work = None if held is None or handle is None else (handle, turn_of(held))
                # A callback first seen after looks that skipped the read,
                # holding a loop that did no work, may have begun at any
                # of them (rule LOOP-09).
                waiting_since = (
                    callback is not None
                    and skipped_before
                    and loop_worked is not None
                    and loop_worked < IDLE_LOOP_CPU_SECONDS
                )
                before_first = last_full_look_before if waiting_since else previous_look
                # A callback first seen as a hold of all of Python ends
                # was running before the hold began, so within a look of
                # the last look (rule LOOP-10).
                first_seen = previous_look + look if gap >= held_after else now
                sightings = 1 if callback is not None else 0
                # Read only when the loop is busy at a look, which is rare.
                first_snapshot = without_the_clock(snapshot_of(loop_frame)) if callback is not None else []
                snapshots = []
                samples = []
                next_snapshot = 0.0
            queue_from = clock()
            queue = self.queue
            # Nothing waiting and nothing watched, the usual look, costs a
            # length read and no more (rule LOOP-12).
            if queue is not None and (queue.waiter is not None or queue.ready):
                # Work waiting while one piece holds the loop, or all of
                # Python is held, waits on that stall, which is recorded
                # as itself (rule LOOP-12).
                covered = sightings >= 2 or gap >= held_after
                piled = queue.look(now, previous_look, covered)
                if piled is not None and not self._report_piled(piled, now):
                    return
            workers_from = clock()
            # On the budget's first step, a quiet look leaves the workers
            # and the recorder alone unless a wait has begun (rule BUD-09).
            quiet_turn = quiet_turn + 1 if quiet_turn + 1 < QUIET_EVERY_LOOKS else 0
            every = not self.quieter or quiet_turn == 0
            workers = self.workers
            if workers is None:
                if every:
                    self._watch_workers()
            elif every or workers.sightings:
                busy = workers.look(now, workers_looked, gap >= held_after)
                workers_looked = now
                if busy is not None and not self._report_workers(busy, now):
                    return
            recorder_from = clock()
            recorder = self.recorder
            if (
                recorder is not None
                and (every or recorder.going or recorder.in_line)
                and not self._watch_recorder(recorder, gap >= held_after)
            ):
                return
            recorder_to = clock()
            callback_seen = callback is not None
            del loop_frame, callback
            parts.loop_clock += clocked - woke
            parts.reading_positions += read - clocked
            parts.walking_stack += walked - read
            parts.queue += workers_from - queue_from
            parts.workers += recorder_from - workers_from
            parts.recorder += recorder_to - recorder_from
            if callback_seen:
                parts.busy_looks += 1
            parts.overslept += max(gap - look, 0.0) if self.looks else 0.0
            if not idle:
                last_full_look_before, last_full_look = last_full_look, now
            previous_look = self.looked_at = now
            self.looks += 1
            self.thread_cpu_seconds = cpu_before + time.thread_time()
            parts.awake += clock() - woke
        # No look to come: a late check waits for none.
        self.looked_at = float("inf")
        LOGGER.debug("Watchdog thread ended")

    def _report_held(
        self, seconds: float, snapshot: list[Frame], elsewhere: Cause | None, cleanup: tuple[float, int] | None,
        ended: float,
    ) -> bool:
        """Hand a hold of the whole of Python to the loop, with when it
        ended."""
        if self._on_held is None:
            return True
        try:
            self._loop.call_soon_threadsafe(self._on_held, seconds, snapshot, elsewhere, cleanup, ended)
        except RuntimeError:
            return False
        return True

    def _report_piled(self, piled: PileUp, ended: float) -> bool:
        """Hand a pile-up to the loop; False once the loop has closed."""
        if self._on_piled is None:
            return True
        try:
            self._loop.call_soon_threadsafe(self._on_piled, *piled, ended)
        except RuntimeError:
            return False
        return True

    def _watch_recorder(self, recorder: RecorderWatch, held_all: bool) -> bool:
        """One look at the recorder's line (rule LOOP-14), and once a
        second whether it has stopped recording; False once the loop has
        closed."""
        try:
            behind = recorder.look(time.monotonic(), held_all)
            if behind is not None and self.on_recorder_behind is not None:
                self._loop.call_soon_threadsafe(self.on_recorder_behind, *behind)
            # After the time behind is told, which reads the counts.
            if recorder.counting != self._writers_counted and self.on_writers is not None:
                self._writers_counted = recorder.counting
                self._loop.call_soon_threadsafe(self.on_writers, recorder.counting)
            self._stopped_check_in -= 1
            if self._stopped_check_in <= 0 and not self.recorder_stopped_said:
                self._stopped_check_in = STOPPED_CHECK_LOOKS
                if recorder_stopped(recorder.instance) and self.on_recorder_stopped is not None:
                    self.recorder_stopped_said = True
                    self._loop.call_soon_threadsafe(self.on_recorder_stopped)
        except RuntimeError:
            return False
        return True

    def _report_workers(self, busy: WorkersBusy, ended: float) -> bool:
        """Hand a wait for the workers to the loop; False once the loop
        has closed."""
        if self._on_workers is None:
            return True
        try:
            self._loop.call_soon_threadsafe(self._on_workers, *busy, ended)
        except RuntimeError:
            return False
        return True

    def _report(
        self, seconds: float, snapshots: list[list[Frame]], collected: tuple[float, int] | None = None,
        samples: list[tuple[float, tuple[tuple[str, str | None], ...]]] | None = None,
        work: HeldWork | None = None, sighting: Sighting | None = None,
    ) -> bool:
        """Hand a stall to the loop, with its samples when it was sampled,
        the piece of work that held the loop, and when it was seen; False once the loop has closed."""
        try:
            self._loop.call_soon_threadsafe(self._on_stall, seconds, snapshots, collected, samples, work, sighting)
        except RuntimeError:
            return False
        return True

    def _sample(
        self, look: float, thread_id: int, held: FrameType,
        samples: list[tuple[float, tuple[tuple[str, str | None], ...]]],
    ) -> None:
        """Wait out one look in pieces, reading the loop's stack at each
        while the callback seen at the last look still runs: each sample
        is the time since the last and the hand-off points on the stack,
        outermost first. Once the callback has ended, the rest of the look
        is slept (rule CAUSE-11)."""
        began = last = time.monotonic()
        end = began + look
        while True:
            remaining = end - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(SAMPLE_EVERY_SECONDS, remaining))
            frame = sys._current_frames().get(thread_id)  # noqa: SLF001 - names only, read from another thread
            if running_callback(frame) is not held:
                del frame
                rest = end - time.monotonic()
                if rest > 0:
                    time.sleep(rest)
                return
            now = time.monotonic()
            samples.append((now - last, hand_offs(frame)))
            last = now
            del frame


class QueueWatch:
    """Watches Home Assistant's queue of work waiting its turn, from the
    watchdog's thread (rule LOOP-12).

    At each look it reads how many pieces of work are waiting and keeps
    an eye on the newest of them. The same piece still waiting at the
    next look has waited a look or more: work is piling up. A
    connection's piece is never the one watched: asyncio queues it again
    each time data comes, so seen twice it may have run many times
    between. When that
    piece has run and work is still waiting, the newest piece then is
    watched in its turn, and the pile-up goes on for as long as each
    watched piece waits a look or more. It ends when the queue empties,
    or a watched piece runs within a look; then it is timed as a stall
    is, to within a look at each end, as one pile-up. On the build
    machine a look while work waits costs 0.2 to 0.6 millionths of a
    second with 5 pieces waiting and 3 to 8 with 500; the thread does not
    call it at all when nothing waits.
    """

    def __init__(self, ready: deque, selector: Any = None) -> None:
        """Hold the queue, and where the connections' work is known;
        nothing is waited on yet."""
        self.ready = ready
        self._selector = selector
        # The connections' pieces of work met in the queue lately, held
        # weakly so that a closed connection is let go.
        self._connections: deque[weakref.ref] = deque(maxlen=CONNECTIONS_REMEMBERED)
        self.waiter: object | None = None
        self.sightings = 0
        self.before_first = self.first_seen = self.last_seen = 0.0
        self.waiter_covered = False
        self.first_waiting = 0
        # The pile-up so far: when its first watched piece began waiting,
        # when its last watched piece that waited a look was last seen
        # and found gone, the most seen waiting, and whose.
        self.piling = False
        self.pile_before = self.pile_first = 0.0
        self.pile_last = self.pile_gone = 0.0
        self.peak = 0
        self.owners: list[tuple[str, int]] = []
        self.owners_read_at = 0

    def look(self, now: float, previous_look: float, covered: bool) -> PileUp | None:
        """One look at the queue: a pile-up that has just ended, with
        its length, the most pieces of work seen waiting, and whose work
        it was; or None."""
        ready = self.ready
        try:
            waiting = len(ready)
            ended: PileUp | None = None
            if covered and self.piling:
                # A stall began: work waiting from now waits on it, and
                # is that stall's (rule LOOP-12). The pile-up so far ends
                # where its last watched piece was found gone.
                ended = self._end()
            if self.waiter is not None:
                # Found by identity first; a piece of work that is not a
                # connection's is never in the queue twice (rule LOOP-12).
                if waiting and self.waiter in ready:
                    self.sightings += 1
                    self.last_seen = now
                    self.waiter_covered = self.waiter_covered or covered
                    if self.sightings == 2 and not self.waiter_covered:
                        if not self.piling:
                            self.piling = True
                            self.pile_before, self.pile_first = self.before_first, self.first_seen
                            self.peak = self.first_waiting
                            self.owners, self.owners_read_at = [], 0
                    if self.piling and not self.waiter_covered:
                        self.peak = max(self.peak, waiting)
                        if waiting >= 2 * self.owners_read_at:
                            # Whose work, read when the pile-up is first
                            # seen and again whenever the queue has
                            # doubled since.
                            self.owners = owners_of(list(ready)[:OWNERS_READ])
                            self.owners_read_at = waiting
                    return ended
                if self.piling and self.sightings >= 2 and not self.waiter_covered:
                    self.pile_last, self.pile_gone = self.last_seen, now
                elif self.piling:
                    # The watched piece ran within a look: the pile-up
                    # has ended, after the look that saw it waiting and
                    # by this one.
                    self.pile_last, self.pile_gone = self.last_seen, now
                    ended = self._end()
                self.waiter = None
            newest = self._newest_to_watch() if waiting else None
            if newest is not None:
                self.waiter = newest
                self.before_first = previous_look
                self.first_seen = self.last_seen = now
                self.sightings = 1
                self.first_waiting = waiting
                self.waiter_covered = covered
            elif self.piling:
                ended = self._end()
            return ended
        except (RuntimeError, IndexError, KeyError):
            # The queue changed as it was read: this look is passed over
            # and the next one reads it again.
            return None

    def _newest_to_watch(self) -> object | None:
        """The newest piece of work waiting that is not a connection's;
        None when there is no other."""
        for piece in reversed(list(self.ready)):
            if not self._is_a_connections(piece):
                return piece
        return None

    def _is_a_connections(self, piece: object) -> bool:
        """Whether a piece of work is one asyncio keeps for a connection,
        reading or writing, and queues again and again. Those met are
        remembered."""
        if any(ref() is piece for ref in self._connections):
            return True
        if self._selector is None:
            return False
        for key in list(self._selector.get_map().values()):
            if isinstance(key.data, tuple) and any(piece is kept for kept in key.data):
                self._connections.append(weakref.ref(piece))
                return True
        return False

    def _end(self) -> PileUp | None:
        """The pile-up's length, from when its first watched piece began
        waiting to when the last look that found its work waiting was
        followed by one that found it gone, each end to within a look
        (rule LOOP-09), with the most seen waiting and whose."""
        self.piling = False
        if not self.pile_gone:
            return None
        shortest = self.pile_last - self.pile_first
        longest = self.pile_gone - self.pile_before
        ended = ((shortest + longest) / 2, self.peak, self.owners)
        self.pile_gone = 0.0
        return ended


@dataclass(slots=True)
class LookParts:
    """Where the watchdog's looks spend their time (rule LOOP-11)."""

    reading_positions: int = 0
    walking_stack: int = 0
    loop_clock: int = 0
    queue: int = 0
    workers: int = 0
    recorder: int = 0
    awake: int = 0
    busy_looks: int = 0
    full_looks: int = 0
    overslept: float = 0.0

    def as_dict(self, looks: int, processor_seconds: float) -> dict[str, Any]:
        """Each part per look, in microseconds. The rest of a look's
        processor time is the thread going to sleep and waking; the rest
        of its time awake is its own bookkeeping."""
        if not looks:
            return {}
        per_look = processor_seconds * 1e6 / looks
        awake = self.awake / 1e3 / looks
        named = (
            self.reading_positions + self.walking_stack + self.loop_clock + self.queue + self.workers + self.recorder
        ) / 1e3 / looks
        return {
            "processor_per_look": round(per_look, 2),
            "reading_every_threads_position": round(self.reading_positions / 1e3 / looks, 2),
            "walking_the_loops_stack": round(self.walking_stack / 1e3 / looks, 2),
            "reading_the_loops_processor_clock": round(self.loop_clock / 1e3 / looks, 2),
            "watching_the_queue": round(self.queue / 1e3 / looks, 2),
            "watching_the_workers": round(self.workers / 1e3 / looks, 2),
            "watching_the_recorder": round(self.recorder / 1e3 / looks, 2),
            "the_rest_of_the_look": round(max(awake - named, 0.0), 2),
            "awake_in_python": round(awake, 2),
            "sleeping_and_waking": round(max(per_look - awake, 0.0), 2),
            "busy_looks_share": round(self.busy_looks / looks, 4),
            "full_looks_share": round(self.full_looks / looks, 4),
            "woke_late_by_milliseconds": round(self.overslept * 1e3 / looks, 3),
        }


def held_elsewhere(gap: float, loop_worked: float | None, program_worked: float, waiting: bool) -> Cause | None:
    """Whose hold of all of Python it was when it was not the event
    loop's: another thread's, or no code's at all, the whole program
    standing still. None for the loop's own. On a machine too busy to
    give the program its time, the loop's share is of what the program
    got (rule CAUSE-06)."""
    if program_worked < gap * PROGRAM_SHARE_OF_A_HOLD:
        return PAUSED
    if loop_worked is None:
        return ANOTHER_THREAD if waiting else None
    return ANOTHER_THREAD if loop_worked < min(gap, program_worked) * LOOP_SHARE_OF_A_HOLD else None


def _thread_cpu(clock: int | None) -> float | None:
    """The loop thread's own processor time, read from the watchdog's
    thread, about a quarter of a millionth of a second on the build
    machine (rule CAUSE-06)."""
    if clock is None:
        return None
    try:
        return time.clock_gettime(clock)
    except OSError:
        return None

