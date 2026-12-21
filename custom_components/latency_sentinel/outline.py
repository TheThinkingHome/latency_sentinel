# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/outline.py, Version: 0.0.9 (2026-12-21)

"""The stall outline, timed or sampled (rule CAUSE-11).

A stall names where the event loop was held: the innermost integration
on its stack. Much of what holds the loop runs inside that integration's
call but is not its own code. When an integration saves a new state,
Home Assistant calls everything listening to that entity in the same
step, and a template that uses the entity renders there.

So Latency Sentinel puts a stopwatch at those hand-off points while
monitoring is on: each state saved, with the listeners it calls, and
each template a tracker renders, named for the entity or automation the
template belongs to. Each step's start, end and depth are kept for a
few seconds, and when a stall ends the steps inside it become its
outline. Steps shorter than a millisecond are not kept: they cannot
explain a stall, and keeping them would cost more than they tell.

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
import sys
import time
from collections import deque
from collections.abc import Callable
from typing import Any

# The places a step is timed, as Home Assistant names them: a state
# saved, with every listener it calls, and a template a tracker renders.
STATE_SAVED = ("homeassistant.core", "StateMachine", "async_set_internal")
TEMPLATE_RENDERED = ("homeassistant.helpers.template", "Template", "async_render_to_info")
PLACES = (STATE_SAVED, TEMPLATE_RENDERED)
# The kinds of step an outline holds; a sampled outline also says the
# time before the stall was first seen.
STATE = "state"
TEMPLATE = "template"
UNSEEN = "not attributed"
# Where each place's function lives, as a stack shows it.
STATE_FUNCTION = ("async_set_internal", "homeassistant/core.py")
TEMPLATE_FUNCTION = ("async_render_to_info", "homeassistant/helpers/template")
# A step shorter than this is not kept (rule CAUSE-11).
SHORTEST_KEPT_SECONDS = 0.001
# The steps kept, newest last: enough for the longest stall's steps
# while the stall is being reported.
STEPS_KEPT = 4096
# An outline holds at most this many steps, the longest kept.
OUTLINE_STEPS_MOST = 40
# The modules a template's owner may come from when it is no entity.
OWNER_WORDS = {
    "homeassistant.components.template.trigger": "a template trigger",
    "homeassistant.helpers.condition": "a template condition",
}


def template_owner(frame: Any) -> str | None:
    """The name of what a tracked template belongs to, read from the
    tracker that is rendering it: the entity whose action it will call,
    or the kind of trigger. Names only (rule CAUSE-11)."""
    tracker = frame.f_locals.get("self") if frame is not None else None
    target = getattr(getattr(tracker, "_job", None), "target", None)
    if target is None:
        return None
    entity_id = getattr(getattr(target, "__self__", None), "entity_id", None)
    if isinstance(entity_id, str):
        return entity_id
    return OWNER_WORDS.get(getattr(target, "__module__", ""), None)


def hand_offs(frame: Any) -> tuple[tuple[str, str | None], ...]:
    """The hand-off points on a stack, outermost first: each state being
    saved, by its entity, and each tracked template rendering, by its
    owner. Read from the watchdog's thread; names only (rule CAUSE-11)."""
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
        frame = frame.f_back
    found.reverse()
    return tuple(found)


def sampled_outline(
    samples: list[tuple[float, tuple[tuple[str, str | None], ...]]], seconds: float
) -> list[tuple[int, str, str | None, float]] | None:
    """A sampled stall's outline: first the time before it was first seen,
    then each hand-off point seen, in the order first seen, with the time
    it was seen, inner points under outer ones (rule CAUSE-11)."""
    if not samples:
        return None
    totals: dict[tuple[tuple[str, str | None], ...], float] = {}
    for weight, path in samples:
        for depth in range(1, len(path) + 1):
            prefix = path[:depth]
            totals[prefix] = totals.get(prefix, 0.0) + weight
    seen = sum(weight for weight, _ in samples)
    outline: list[tuple[int, str, str | None, float]] = [(0, UNSEEN, None, round(max(seconds - seen, 0.0), 4))]
    # Each point once, in the order first seen, its own inner points
    # straight after it.
    emitted: set[tuple[tuple[str, str | None], ...]] = set()

    def emit(prefix: tuple[tuple[str, str | None], ...]) -> None:
        emitted.add(prefix)
        kind, name = prefix[-1]
        outline.append((len(prefix) - 1, kind, name, round(totals[prefix], 4)))
        for inner in totals:
            if len(inner) == len(prefix) + 1 and inner[:-1] == prefix and inner not in emitted:
                emit(inner)

    for prefix in totals:
        if len(prefix) == 1 and prefix not in emitted:
            emit(prefix)
    return outline[:OUTLINE_STEPS_MOST + 1]


class Steps:
    """Times each hand-off point while installed, and keeps the steps a
    millisecond or longer for a few seconds (rule CAUSE-11)."""

    def __init__(self) -> None:
        """Nothing is timed until installed."""
        self.kept: deque[tuple[float, float, int, str, str | None]] = deque(maxlen=STEPS_KEPT)
        self.depth = 0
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
            timed = self._state_timed(original) if (module_name, class_name, name) == STATE_SAVED else self._template_timed(original)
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
        calls, depth, kept = self.calls, self.depth, len(self.kept)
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
        self.depth = 0

    def _keep(self, began: float, kind: str, name: str | None, depth: int) -> None:
        ended = time.monotonic()
        if ended - began >= SHORTEST_KEPT_SECONDS:
            self.kept.append((began, ended, depth, kind, name))

    def _state_timed(self, original: Callable[..., Any]) -> Callable[..., Any]:
        steps = self

        def timed(machine: Any, entity_id: Any, *args: Any, **kwargs: Any) -> Any:
            steps.calls += 1
            depth = steps.depth
            steps.depth = depth + 1
            began = time.monotonic()
            try:
                return original(machine, entity_id, *args, **kwargs)
            finally:
                steps.depth = depth
                steps._keep(began, STATE, entity_id if isinstance(entity_id, str) else None, depth)

        return timed

    def _template_timed(self, original: Callable[..., Any]) -> Callable[..., Any]:
        steps = self

        def timed(template: Any, *args: Any, **kwargs: Any) -> Any:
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
                    steps.kept.append((began, ended, depth, TEMPLATE, owner))

        return timed

    # ------------------------------------------------------- the outline

    def outline(
        self, since: float, until: float, seconds: float, look: float
    ) -> list[tuple[int, str, str | None, float]] | None:
        """The steps that ran inside a stall of `seconds`, seen at `look`,
        reported between two times on the loop's clock, in the order they began, each with
        its depth under the stall, its kind, its name and how long it
        took; None when no step inside it was kept (rule CAUSE-11).

        The window reaches a look or two before the stall, so a step from
        the work just before it can fall inside: the newest outermost
        steps are taken, with all inside them, while together they fit
        in the stall: its length is known to within one look."""
        inside = sorted(
            (step for step in self.kept if step[0] >= since and step[1] <= until), key=lambda step: (step[0], step[2])
        )
        if not inside:
            return None
        outer = [step for step in inside if step[2] == 0]
        chosen: list[tuple[float, float, int, str, str | None]] = []
        total = 0.0
        for began, ended, *_ in reversed(outer):
            total += ended - began
            if total > seconds + look and chosen:
                break
            chosen.extend(step for step in inside if began <= step[0] and step[1] <= ended)
        if not outer:
            chosen = inside
        chosen = sorted(set(chosen), key=lambda step: (step[0], step[2]))
        if len(chosen) > OUTLINE_STEPS_MOST:
            chosen = sorted(chosen, key=lambda step: step[1] - step[0], reverse=True)[:OUTLINE_STEPS_MOST]
            chosen.sort(key=lambda step: (step[0], step[2]))
        top = min(step[2] for step in chosen)
        return [(depth - top, kind, name, round(ended - began, 4)) for began, ended, depth, kind, name in chosen]
