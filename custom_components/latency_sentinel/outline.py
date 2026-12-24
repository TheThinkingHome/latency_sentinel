# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/outline.py, Version: 0.1.0 (2026-12-24), build 3

"""The stall outline, timed or sampled (rule CAUSE-11).

A stall names where the event loop was held: the innermost integration
on its stack. Much of what holds the loop runs inside that integration's
call but is not its own code. When an integration saves a new state,
Home Assistant calls everything listening to that entity in the same
step, and a template that uses the entity renders there.

So Latency Sentinel puts a stopwatch at those hand-off points while
monitoring is on: each state saved, with the listeners it calls, each
template a tracker renders, named for the entity or automation the
template belongs to, each automation set off, and each step of a script
or an automation's actions. An automation and a script step are
coroutines: each stretch of one between two waits is timed, since that
is when it holds the loop; its waits are not. Each step's start, end
and depth are kept for a few seconds, with the piece of work it ran in,
and when a stall ends the steps of that piece of work become its
outline; whatever else the loop ran just before or after is left out,
an earlier message of the same network connection too. Python's garbage
collection is a step too, where it ran: it is no integration's own work.

A step shorter than a millisecond is not kept by name: it explains
nothing alone. Hundreds of them can hold the loop together, so their
number and time are added up, and the outline says them in one row for
each kind, with the steps past the longest it lists.

When the stopwatch costs more than the budget allows, the outline is
sampled instead: once the watchdog has seen a callback running, it reads
the loop's stack every hundredth of a second while that callback lasts,
and notes the same hand-off points on it. Each step's time is the time
it was seen, and the time before the callback was first seen is said as
not attributed (rule BUD-11).

Only names are read: an entity id, never a value or a template's text.
A place that is not as expected is left alone and said once in the log.
"""

from __future__ import annotations

import functools
import heapq
import sys
import threading
import time
import weakref
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .watchdog import Sighting

# The places a step is timed, as Home Assistant names them: a state
# saved, with every listener it calls, and a template a tracker renders.
STATE_SAVED = ("homeassistant.core", "StateMachine", "async_set_internal")
TEMPLATE_RENDERED = ("homeassistant.helpers.template", "Template", "async_render_to_info")
AUTOMATION_SET_OFF = ("homeassistant.components.automation", "AutomationEntity", "async_trigger")
SCRIPT_STEP_RUN = ("homeassistant.helpers.script", "_ScriptRun", "_async_step")
PLACES = (STATE_SAVED, TEMPLATE_RENDERED, AUTOMATION_SET_OFF, SCRIPT_STEP_RUN)
# The kinds of step an outline holds; a sampled outline also says the
# time before the stall was first seen.
STATE = "state"
TEMPLATE = "template"
AUTOMATION = "automation"
SCRIPT_STEP = "script step"
UNSEEN = "not attributed"
GARBAGE = "garbage collection"
# A row for the steps of one kind an outline does not list: this before
# the kind, and how many there were where a step has its name.
MORE = "more: "
# Where each place's function lives, as a stack shows it.
STATE_FUNCTION = ("async_set_internal", "homeassistant/core.py")
TEMPLATE_FUNCTION = ("async_render_to_info", "homeassistant/helpers/template")
AUTOMATION_FUNCTION = ("async_trigger", "homeassistant/components/automation/")
SCRIPT_STEP_FUNCTION = ("_async_step", "homeassistant/helpers/script.py")
# The kinds of script step named by their key when a step has no alias
# and calls no action, in the order looked for.
STEP_KEYS = (
    "delay", "wait_template", "wait_for_trigger", "condition", "choose", "if", "repeat", "parallel",
    "sequence", "variables", "event", "scene", "stop", "device_id", "set_conversation_response",
)
# A step shorter than this is not kept (rule CAUSE-11).
SHORTEST_KEPT_SECONDS = 0.001
# The steps kept, newest last: enough for the longest stall's steps
# while the stall is being reported.
STEPS_KEPT = 4096
# The outermost steps kept by number and time alone are added up over
# stretches this long, and this many stretches are kept.
ADDED_UP_SECONDS = 0.02
STRETCHES_KEPT = 3000
# The short steps in one stretch before whose work they are is read.
MANY_SHORT = 8
# An outline lists at most this many steps, the longest.
OUTLINE_STEPS_MOST = 40
# The modules a template's owner may come from when it is no entity.
OWNER_WORDS = {
    "homeassistant.components.template.trigger": "a template trigger",
    "homeassistant.helpers.condition": "a template condition",
    "homeassistant.helpers.event": "a script's wait",
    "homeassistant.components.websocket_api": "an open dashboard",
}
# Where the packages of integrations live, by the module's name.
INTEGRATION_PACKAGES = ("homeassistant.components.", "custom_components.")
# The frame of the piece of work the loop is running, as a stack shows it.
WORK_FUNCTION = ("_run", "asyncio/events.py")
# What asyncio's loop calls the time it works out at the start of a turn.
TURN_NAME = "end_time"

# A piece of work the loop ran: its handle, and the loop's turn. The one
# holding the loop has the handle itself, a step kept only a weak one.
type Work = tuple[weakref.ref[Any], float | None]
type HeldWork = tuple[Any, float | None]


def turn_of(work_frame: Any) -> float | None:
    """The loop's turn a piece of work runs in: the time asyncio works
    out once at each turn, read from the frame that runs the work. None
    when it cannot be read."""
    loop_frame = work_frame.f_back
    turn = None if loop_frame is None else loop_frame.f_locals.get(TURN_NAME)
    return turn if isinstance(turn, float) else None


def work_of(frame: Any) -> Work | None:
    """The piece of work a frame is running in: asyncio's own handle for
    the callback, held weakly so it is let go as asyncio lets it go, and
    the loop's turn. A network connection has one handle for every
    message it reads, and the loop runs it once a turn at most, so the
    two together are one run of it. None outside the loop's callbacks, or
    when it cannot be read."""
    while frame is not None:
        code = frame.f_code
        if code.co_name == WORK_FUNCTION[0] and code.co_filename.replace("\\", "/").endswith(WORK_FUNCTION[1]):
            handle = frame.f_locals.get("self")
            try:
                return None if handle is None else (weakref.ref(handle), turn_of(frame))
            except TypeError:
                return None
        frame = frame.f_back
    return None


def template_owner(frame: Any) -> str | None:
    """The name of what a tracked template belongs to, read from the
    tracker that is rendering it: the entity whose action it will call,
    the kind of trigger, an open dashboard whose card holds it, or the
    integration that tracks it. Names only (rule CAUSE-11)."""
    if frame is None:
        return None
    target = getattr(getattr(frame.f_locals.get("self"), "_job", None), "target", None)
    entity_id = getattr(getattr(target, "__self__", None), "entity_id", None)
    if isinstance(entity_id, str):
        return entity_id
    # Not tracked for an entity: named by the code that asked for it.
    module = frame.f_globals.get("__name__") if target is None else getattr(target, "__module__", None)
    if not isinstance(module, str):
        return None
    for place, words in OWNER_WORDS.items():
        if module == place or module.startswith(f"{place}."):
            return words
    for package in INTEGRATION_PACKAGES:
        if module.startswith(package):
            return f"a template of {module.removeprefix(package).split('.')[0]}"
    return None


def script_step_name(run: Any) -> str | None:
    """A script step by name: the script's or automation's name, the
    step's number and what it does, its alias if it has one, else the
    action it calls or its kind (rule CAUSE-11). Names only."""
    script = getattr(run, "_script", None)
    name = getattr(script, "name", None)
    step = getattr(run, "_step", None)
    action = getattr(run, "_action", None)
    if not isinstance(name, str) or not isinstance(step, int):
        return None
    what = "step"
    if isinstance(action, dict):
        alias = action.get("alias")
        called = action.get("action", action.get("service"))
        if isinstance(alias, str):
            what = alias
        elif isinstance(called, str):
            what = called
        else:
            what = next((key for key in STEP_KEYS if key in action), "step")
    return f"{name}, step {step + 1}: {what}"


def hand_offs(frame: Any) -> tuple[tuple[str, str | None], ...]:
    """The hand-off points on a stack, outermost first: each state being
    saved, by its entity, each tracked template rendering, by its owner,
    each automation set off, by its entity, and each script step, by its
    name. Read from the watchdog's thread; names only (rule CAUSE-11)."""
    found: list[tuple[str, str | None]] = []
    while frame is not None:
        code = frame.f_code
        name = code.co_name
        if name == STATE_FUNCTION[0] and code.co_filename.replace("\\", "/").endswith(STATE_FUNCTION[1]):
            entity_id = frame.f_locals.get("entity_id")
            found.append((STATE, entity_id if isinstance(entity_id, str) else None))
        elif name == TEMPLATE_FUNCTION[0] and TEMPLATE_FUNCTION[1] in code.co_filename.replace("\\", "/"):
            try:
                owner = template_owner(frame.f_back)
            except (AttributeError, ValueError):
                owner = None
            found.append((TEMPLATE, owner))
        elif name == AUTOMATION_FUNCTION[0] and AUTOMATION_FUNCTION[1] in code.co_filename.replace("\\", "/"):
            entity_id = getattr(frame.f_locals.get("self"), "entity_id", None)
            found.append((AUTOMATION, entity_id if isinstance(entity_id, str) else None))
        elif name == SCRIPT_STEP_FUNCTION[0] and code.co_filename.replace("\\", "/").endswith(SCRIPT_STEP_FUNCTION[1]):
            found.append((SCRIPT_STEP, script_step_name(frame.f_locals.get("self"))))
        frame = frame.f_back
    found.reverse()
    return tuple(found)


type Step = tuple[int, str, str | None, float]
# A step as it is kept: when it began and ended, its depth, its kind, its
# name, and for an outermost one the piece of work it ran in.
type KeptStep = tuple[float, float, int, str, str | None, Work | None]


@dataclass(slots=True)
class Stretch:
    """Steps kept by number and time alone, over a fiftieth of a second:
    when it began, each kind's number and time, the work they ran in once
    read, and how many there are."""

    began: float
    kinds: dict[str, list[float]]
    work: Work | None = None
    steps: int = 1


def ran_in(kept: Work, work: HeldWork) -> bool:
    """Whether a step kept with `kept` ran in this piece of work."""
    return kept[0]() is work[0] and kept[1] == work[1]


def same_work(one: Work | None, other: Work | None) -> bool:
    """Whether two steps were kept with the same piece of work."""
    if one is None or other is None:
        return one is other
    return one[0] is other[0] and one[1] == other[1]


def more_rows(left_out: dict[str, list[float]]) -> list[Step]:
    """One row for each kind of step an outline leaves out: how many
    there were and how long they took together, longest first."""
    rows: list[Step] = [
        (0, MORE + kind, str(int(number)), round(seconds, 4))
        for kind, (number, seconds) in left_out.items() if seconds >= SHORTEST_KEPT_SECONDS
    ]
    return sorted(rows, key=lambda row: row[3], reverse=True)


def sampled_outline(
    samples: list[tuple[float, tuple[tuple[str, str | None], ...]]], seconds: float, garbage: float = 0.0
) -> list[Step] | None:
    """A sampled stall's outline: first the time before it was first seen,
    then Python's garbage collection, which no sample can see, then each
    hand-off point seen, in the order first seen, with the time it was
    seen, inner points under outer ones (rule CAUSE-11). A stall as long
    as a minute is worked out in a few thousandths of a second."""
    if not samples:
        return None
    totals: dict[tuple[tuple[str, str | None], ...], float] = {}
    inner: dict[tuple[tuple[str, str | None], ...], list[tuple[tuple[str, str | None], ...]]] = {}
    for weight, path in samples:
        for depth in range(1, len(path) + 1):
            prefix = path[:depth]
            if prefix not in totals:
                totals[prefix] = 0.0
                inner.setdefault(path[: depth - 1], []).append(prefix)
            totals[prefix] += weight
    unseen = max(seconds - sum(weight for weight, _ in samples), 0.0)
    garbage = min(garbage, unseen)
    outline: list[Step] = [(0, UNSEEN, None, round(unseen - garbage, 4))]
    if garbage >= SHORTEST_KEPT_SECONDS:
        outline.append((0, GARBAGE, None, round(garbage, 4)))
    # The longest points: one is never shorter than what is inside it, and
    # was seen first, so a point listed has what it is under listed too.
    listed = set(heapq.nlargest(OUTLINE_STEPS_MOST, totals, key=totals.__getitem__))
    left_out: dict[str, list[float]] = {}

    def emit(prefix: tuple[tuple[str, str | None], ...]) -> None:
        kind, name = prefix[-1]
        outline.append((len(prefix) - 1, kind, name, round(totals[prefix], 4)))
        for further in inner.get(prefix, ()):
            if further in listed:
                emit(further)

    for prefix in inner.get((), ()):
        if prefix in listed:
            emit(prefix)
        else:
            added = left_out.setdefault(prefix[0][0], [0, 0.0])
            added[0] += 1
            added[1] += totals[prefix]
    return outline + more_rows(left_out)


class Steps:
    """Times each hand-off point while installed, and keeps the steps a
    millisecond or longer for a few seconds (rule CAUSE-11)."""

    def __init__(self) -> None:
        """Nothing is timed until installed."""
        self.kept: deque[KeptStep] = deque()
        # The outermost steps too short to keep, and those let go when
        # more came than are kept: over each fiftieth of a second, when it
        # began, each kind's number and time, and for those let go the
        # work they ran in.
        self.short: deque[Stretch] = deque(maxlen=STRETCHES_KEPT)
        self.let_go: deque[Stretch] = deque(maxlen=STRETCHES_KEPT)
        self.depth = 0
        # The event loop's thread, the only one timed: a state saved from
        # another would leave the depth wrong for good.
        self.loop_thread_id = 0
        self.calls = 0
        self.unreadable: list[str] = []
        self.installed = False
        self._originals: list[tuple[Any, str, Any, Any]] = []
        # The processor time one timed call adds, measured when installed,
        # so the calls can be counted in Latency Sentinel's own cost
        # (rule LOOP-08).
        self.call_seconds = 0.0

    # ------------------------------------------------------- the stopwatch

    def install(self) -> None:
        """Put a stopwatch at each place; a place that is not as expected
        is left alone and named in `unreadable`."""
        self.unreadable = []
        self.loop_thread_id = threading.get_ident()
        if self._originals:
            return
        for module_name, class_name, name in PLACES:
            try:
                owner = getattr(__import__(module_name, fromlist=[class_name]), class_name)
                original = owner.__dict__[name]
            except (ImportError, AttributeError, KeyError):
                original = None
            if original is None or not callable(original):
                self.unreadable.append(f"{class_name}.{name}")
                continue
            place = (module_name, class_name, name)
            if place == STATE_SAVED:
                timed = self._state_timed(original)
            elif place == TEMPLATE_RENDERED:
                timed = self._template_timed(original)
            elif place == AUTOMATION_SET_OFF:
                timed = self._coroutine_timed(original, AUTOMATION, _automation_name)
            else:
                timed = self._coroutine_timed(original, SCRIPT_STEP, script_step_name)
            ours = functools.wraps(original)(timed)
            setattr(owner, name, ours)
            self._originals.append((owner, name, original, ours))
        self.installed = bool(self._originals)
        if self.installed and not self.call_seconds:
            self.call_seconds = self._measure_call()

    def _measure_call(self) -> float:
        """The processor time the stopwatch adds to one call: the same
        empty call made with and without it, a few thousand times."""
        def bare(_: Any, __: Any) -> None:
            return None

        timed = self._state_timed(bare)
        calls, depth, kept, short = self.calls, self.depth, len(self.kept), list(self.short)
        rounds = 2000
        began = time.thread_time()
        for _ in range(rounds):
            bare(None, None)
        plain = time.thread_time() - began
        began = time.thread_time()
        for _ in range(rounds):
            timed(None, None)
        with_watch = time.thread_time() - began
        self.calls, self.depth = calls, depth
        while len(self.kept) > kept:
            self.kept.pop()
        self.short.clear()
        self.short.extend(short)
        return max(with_watch - plain, 0.0) / rounds

    @property
    def processor_seconds(self) -> float:
        """The processor time the stopwatch has added since installed."""
        return self.calls * self.call_seconds

    def uninstall(self) -> None:
        """Give each place back as it was, unless something else has
        replaced it since, and forget the steps kept."""
        for owner, name, original, ours in self._originals:
            if owner.__dict__.get(name) is ours:
                setattr(owner, name, original)
        self._originals = []
        self.installed = False
        self.kept.clear()
        self.short.clear()
        self.let_go.clear()
        self.depth = 0

    @staticmethod
    def _add_up(
        stretches: deque[Stretch], began: float, kind: str, seconds: float,
        work: Work | None = None,
    ) -> None:
        """Add one step to its stretch by number and time. Whose work a
        short step is, is read from the stack only when many come at once,
        and once a stretch: alone it explains nothing, and there are too
        many to read each."""
        last = stretches[-1] if stretches else None
        if last is None or began - last.began > ADDED_UP_SECONDS or (work is not None and not same_work(last.work, work)):
            stretches.append(Stretch(began, {kind: [1, seconds]}, work))
            return
        last.steps += 1
        if last.steps == MANY_SHORT and work is None:
            last.work = work_of(sys._getframe(2))  # noqa: SLF001 - whose work, read from the caller
        added = last.kinds.get(kind)
        if added is None:
            last.kinds[kind] = [1, seconds]
        else:
            added[0] += 1
            added[1] += seconds

    def _hold(self, began: float, ended: float, depth: int, kind: str, name: str | None) -> None:
        """Keep one step by name. The oldest is let go when there are too
        many, an outermost one by number and time."""
        if len(self.kept) >= STEPS_KEPT:
            old = self.kept.popleft()
            if old[2] == 0:
                self._add_up(self.let_go, old[0], old[3], old[1] - old[0], old[5])
        work = work_of(sys._getframe(2)) if depth == 0 else None  # noqa: SLF001 - whose work, read from the caller
        self.kept.append((began, ended, depth, kind, name, work))

    def garbage_collected(self, began: float, ended: float) -> None:
        """Python's garbage collection on the loop's thread, a step where
        it ran: under the step it interrupted, if one was running."""
        if self.installed and ended - began >= SHORTEST_KEPT_SECONDS:
            self._hold(began, ended, self.depth, GARBAGE, None)

    def _state_timed(self, original: Callable[..., Any]) -> Callable[..., Any]:
        steps, get_ident = self, threading.get_ident

        def timed(machine: Any, entity_id: Any, *args: Any, **kwargs: Any) -> Any:
            if get_ident() != steps.loop_thread_id:
                return original(machine, entity_id, *args, **kwargs)
            steps.calls += 1
            depth = steps.depth
            steps.depth = depth + 1
            began = time.monotonic()
            try:
                return original(machine, entity_id, *args, **kwargs)
            finally:
                steps.depth = depth
                ended = time.monotonic()
                if ended - began >= SHORTEST_KEPT_SECONDS:
                    steps._hold(began, ended, depth, STATE, entity_id if isinstance(entity_id, str) else None)
                elif depth == 0:
                    steps._add_up(steps.short, began, STATE, ended - began)

        return timed

    def _coroutine_timed(
        self, original: Callable[..., Any], kind: str, namer: Callable[[Any], str | None]
    ) -> Callable[..., Any]:
        """A coroutine timed stretch by stretch: each run of it between
        two waits holds the loop, and is kept as a step of its own when a
        millisecond or longer; the waits are not counted."""
        steps = self

        async def timed(owner: Any, *args: Any, **kwargs: Any) -> Any:
            return await _Stretches(steps, original(owner, *args, **kwargs), kind, owner, namer)

        return timed

    def _template_timed(self, original: Callable[..., Any]) -> Callable[..., Any]:
        steps, get_ident = self, threading.get_ident

        def timed(template: Any, *args: Any, **kwargs: Any) -> Any:
            if get_ident() != steps.loop_thread_id:
                return original(template, *args, **kwargs)
            steps.calls += 1
            depth = steps.depth
            steps.depth = depth + 1
            began = time.monotonic()
            try:
                return original(template, *args, **kwargs)
            finally:
                steps.depth = depth
                ended = time.monotonic()
                if ended - began >= SHORTEST_KEPT_SECONDS:
                    # The owner is read only for a step worth keeping.
                    try:
                        owner = template_owner(sys._getframe(1))  # noqa: SLF001 - names only, read from the caller
                    except (AttributeError, ValueError):
                        owner = None
                    steps._hold(began, ended, depth, TEMPLATE, owner)
                elif depth == 0:
                    steps._add_up(steps.short, began, TEMPLATE, ended - began)

        return timed

    # ------------------------------------------------------- the outline

    def _own(self, sighting: Sighting, work: HeldWork | None) -> list[KeptStep]:
        """The steps kept by name that ran in the piece of work that held
        the loop, outermost first, in the order they began."""
        near = sorted(
            (step for step in list(self.kept) if step[1] >= sighting.before and step[0] <= sighting.after),
            key=lambda step: (step[0], step[2]),
        )
        chosen: list[KeptStep] = []
        until: float | None = None
        for step in near:
            if step[2] == 0:
                if work is not None:
                    own = step[5] is not None and ran_in(step[5], work)
                else:
                    own = step[0] < sighting.last and step[1] > sighting.first
                until = step[1] if own else None
                if own:
                    chosen.append(step)
            elif until is not None and step[1] <= until:
                chosen.append(step)
        return chosen

    def span(self, sighting: Sighting, work: HeldWork | None) -> tuple[float, float]:
        """When the stall began and ended, from its sightings, widened to
        hold its own steps, whose times are exact (rule LOOP-09)."""
        own = self._own(sighting, work) if work is not None else []
        if not own:
            return sighting.began, sighting.ended
        return min(sighting.began, own[0][0]), max(sighting.ended, *(step[1] for step in own))

    def outline(self, seconds: float, sighting: Sighting, work: HeldWork | None = None) -> list[Step] | None:
        """The steps that ran inside a stall of `seconds`, in the order
        they began, each with its depth under the stall, its kind, its
        name and how long it took; then one row for each kind not listed,
        by number and time. None when no step inside it was seen (rule
        CAUSE-11).

        The looks that bound the stall are up to a look away from it on
        either side, and its report can come later still, so steps of
        other work lie close by. Only those that ran in `work`, the piece
        of work that held the loop, are taken. When that could not be read,
        those running between its first and last sighting are: they can
        be no other's. So are the few short steps whose work was not read.
        Each list is copied before it is read, since Python may collect
        garbage, and so add a step, while it is. A stall of many thousand
        steps is worked out in one pass over them."""
        chosen = self._own(sighting, work)
        listed = set(range(len(chosen)))
        if len(chosen) > OUTLINE_STEPS_MOST:
            listed = set(heapq.nlargest(
                OUTLINE_STEPS_MOST, range(len(chosen)), key=lambda index: chosen[index][1] - chosen[index][0]
            ))
        # What is not listed, by number and time: the short, those let go
        # and those past the longest; never more than the time that is left.
        left_out: dict[str, list[float]] = {}
        for index, (began, ended, depth, kind, _name, _work) in enumerate(chosen):
            if depth == 0 and index not in listed:
                added = left_out.setdefault(kind, [0, 0.0])
                added[0] += 1
                added[1] += ended - began
        first, last = sighting.first, sighting.last
        if chosen:
            first, last = min(first, chosen[0][0]), max(last, *(step[1] for step in chosen))
        for stretches in (self.short, self.let_go):
            for stretch in reversed(list(stretches)):
                if stretch.began < sighting.before - ADDED_UP_SECONDS:
                    break
                if work is not None and stretch.work is not None:
                    if not ran_in(stretch.work, work):
                        continue
                elif not first <= stretch.began <= last:
                    continue
                for kind, (number, taken) in stretch.kinds.items():
                    added = left_out.setdefault(kind, [0, 0.0])
                    added[0] += number
                    added[1] += taken
        top = min((step[2] for step in chosen), default=0)
        rows: list[Step] = [
            (step[2] - top, step[3], step[4], round(step[1] - step[0], 4))
            for index, step in enumerate(chosen) if index in listed
        ]
        room = max(seconds - sum(row[3] for row in rows if row[0] == 0), 0.0)
        for row in more_rows(left_out):
            if room < SHORTEST_KEPT_SECONDS:
                break
            rows.append((*row[:3], round(min(row[3], room), 4)))
            room -= row[3]
        return rows or None


def _automation_name(automation: Any) -> str | None:
    """An automation by its entity ID."""
    entity_id = getattr(automation, "entity_id", None)
    return entity_id if isinstance(entity_id, str) else None


class _Stretches:
    """Drives a coroutine, timing each stretch of it between two waits
    as a step (rule CAUSE-11). Its name is read only for a stretch worth
    keeping."""

    __slots__ = ("_coroutine", "_kind", "_namer", "_owner", "_steps")

    def __init__(self, steps: Steps, coroutine: Any, kind: str, owner: Any, namer: Callable[[Any], str | None]) -> None:
        self._steps = steps
        self._coroutine = coroutine
        self._kind = kind
        self._owner = owner
        self._namer = namer

    def _kept(self, began: float, depth: int) -> None:
        steps = self._steps
        steps.depth = depth
        ended = time.monotonic()
        if ended - began >= SHORTEST_KEPT_SECONDS:
            try:
                name = self._namer(self._owner)
            except (AttributeError, TypeError, ValueError):
                name = None
            steps._hold(began, ended, depth, self._kind, name)
        elif depth == 0:
            steps._add_up(steps.short, began, self._kind, ended - began)

    def __await__(self) -> Any:
        inner = self._coroutine.__await__()
        steps = self._steps
        sent: Any = None
        thrown: BaseException | None = None
        while True:
            steps.calls += 1
            depth = steps.depth
            steps.depth = depth + 1
            began = time.monotonic()
            try:
                if thrown is not None:
                    error, thrown = thrown, None
                    waiting = inner.throw(error)
                else:
                    waiting = inner.send(sent)
            except StopIteration as finished:
                self._kept(began, depth)
                return finished.value
            except BaseException:
                self._kept(began, depth)
                raise
            self._kept(began, depth)
            try:
                sent = yield waiting
            except GeneratorExit:
                inner.close()
                raise
            except BaseException as error:  # noqa: BLE001 - handed on to the coroutine it belongs to
                sent, thrown = None, error
