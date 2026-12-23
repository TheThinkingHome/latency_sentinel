# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/budget.py, Version: 0.0.9 (2026-12-22)

"""The budget: the processor time Latency Sentinel may use.

Each minute Latency Sentinel notes its own processor time. Over the
last 15 minutes that gives its cost in seconds an hour, and the share of
the budget it is using. Over the budget, one kind of detection gives
way, one step at a time: the step that saves the most first, those not
kept at full detail before those kept. A step that would save almost
nothing waits until the rest are taken. Well under the budget for an
hour, the last step is taken back (rules BUD-01 to BUD-07).
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from .const import (
    AUTOMATIONS_FULL,
    AUTOMATIONS_PAUSED,
    AUTOMATIONS_STALLED_ONLY,
    DETECTION_AUTOMATIONS,
    DETECTION_KINDS,
    DETECTION_STALLS,
    LOGGER,
    OUTLINE_KIND,
    OUTLINE_OFF,
    OUTLINE_SAMPLED,
    OUTLINE_TIMED,
    SIGNAL_UPDATED,
)
from .watchdog import LOOK_SECONDS

if TYPE_CHECKING:
    from .loop_watch import LoopWatch

# The cost is worked out over this long, from a note taken each minute;
# nothing steps until it has been measured that long (rule BUD-02).
MEASURE_SECONDS = 15 * 60
# After a step, no further step until the measure has seen its effect
# (rule BUD-06).
HOLD_AFTER_STEP_SECONDS = MEASURE_SECONDS
# A step is taken back after this long under this share of the budget
# (rule BUD-06).
STEP_BACK_SHARE_PERCENT = 70.0
STEP_BACK_AFTER_SECONDS = 3600

# A step that would save less than this share of the budget is taken only
# when no other is left: it gives up detail for nothing (rule BUD-03).
SMALL_SAVING_PERCENT = 5.0

# The looks stall watching gives way to, in order; it never stops
# (rule BUD-04).
COARSER_LOOKS = (0.15, 0.2)

# The first step, before any detection gives way: the recorder and the
# worker threads looked at once a second while nothing waits, and every
# look while something does (rule BUD-09).
WATCHING_KIND = "watching"
WATCHING_EVERY_LOOK = "every look"
WATCHING_QUIETER = "once a second while quiet"

# Steps kept for the diagnostics download, the newest last.
STEPS_LISTED = 100


# What a step back to full detail at a restart or a reload is recorded as
# (rules BUD-06, BUD-07).
HAPPENED_STARTED = "full detail at start"
# Back at full detail because what is kept at full detail changed, so the
# old steps no longer meant the same (rule BUD-10).
HAPPENED_SETTINGS = "full detail after a settings change"

@dataclass(frozen=True, slots=True)
class Rung:
    """One step down the ladder: a kind of detection and what it gives
    way to."""

    kind: str
    setting: float | str


def ladder(full_detail: list[str], outline: bool = True) -> list[Rung]:
    """The steps in the order they are taken when nothing is known of what
    each would save: the lighter watch on the recorder and the workers
    first (rule BUD-09); then the kinds not kept at full detail, then
    those kept; within each, the built-in order:
    automation timing, the stall outline (sampled, then none, and only
    when it is kept), then stalls (rules BUD-03, BUD-11)."""
    kinds = [kind for kind in DETECTION_KINDS if outline or kind != OUTLINE_KIND]
    order = [kind for kind in kinds if kind not in full_detail]
    order += [kind for kind in kinds if kind in full_detail]
    rungs: list[Rung] = [Rung(WATCHING_KIND, WATCHING_QUIETER)]
    for kind in order:
        if kind == OUTLINE_KIND:
            rungs += [Rung(OUTLINE_KIND, OUTLINE_SAMPLED), Rung(OUTLINE_KIND, OUTLINE_OFF)]
        elif kind == DETECTION_AUTOMATIONS:
            rungs += [Rung(kind, AUTOMATIONS_STALLED_ONLY), Rung(kind, AUTOMATIONS_PAUSED)]
        elif kind == DETECTION_STALLS:
            rungs += [Rung(kind, look) for look in COARSER_LOOKS]
    return rungs


@dataclass(slots=True)
class BudgetStep:
    """One step down or back, or a time over the budget with nowhere
    left to step, as the database keeps it (rule BUD-07)."""

    at: datetime
    happened: str
    level: int
    look_seconds: float
    automations: str
    seconds_per_hour: float
    used_percent: float
    watching: str = WATCHING_EVERY_LOOK
    # How the stall outline was kept at the step (rule BUD-11).
    outline: str = OUTLINE_TIMED

    @property
    def local_date(self) -> str:
        """The day of the step, in Home Assistant's own time zone."""
        return dt_util.as_local(self.at).date().isoformat()

    def as_dict(self) -> dict[str, Any]:
        """The step as plain data for the diagnostics download."""
        return {
            "at_utc": self.at.isoformat(),
            "happened": self.happened,
            "level": self.level,
            "look_seconds": self.look_seconds,
            "automation_timing": self.automations,
            "watching": self.watching,
            "outline": self.outline,
            "seconds_per_hour": round(self.seconds_per_hour, 3),
            "budget_used_percent": round(self.used_percent, 1),
        }


class Budget:
    """Measures Latency Sentinel's own cost against the budget and steps
    the detection along the ladder to stay within it."""

    def __init__(
        self,
        watch: LoopWatch,
        seconds_per_hour: float,
        full_detail: list[str],
        clock: Callable[[], float] = time.monotonic,
        outline: bool = True,
    ) -> None:
        """Hold the setting and the ladder; nothing runs until start."""
        self.watch = watch
        self.seconds_per_hour_allowed = float(seconds_per_hour)
        self.full_detail = list(full_detail)
        self.outline_kept = outline
        self.rungs = ladder(self.full_detail, outline)
        self.level = 0
        self._clock = clock
        # When, the processor time used by then, and each kind's part of it.
        self._notes: deque[tuple[float, float, dict[str, float]]] = deque()
        self.running = False
        self._last_change: float | None = None
        self._last_over_noted: float | None = None
        self._under_since: float | None = None
        self.measured_per_hour: float | None = None
        self.measured_seconds = 0.0
        self.steps_today: list[BudgetStep] = []
        self.unwritten: list[BudgetStep] = []

    # ------------------------------------------------- what it shows

    @property
    def fully_measured(self) -> bool:
        """Whether the last 15 minutes have been measured in full, so the
        figure stands for them (rules BUD-02, LOOP-08)."""
        return self.measured_seconds >= MEASURE_SECONDS - 1

    @property
    def used_percent(self) -> float | None:
        """The share of the budget used over the last 15 minutes."""
        if self.measured_per_hour is None:
            return None
        return self.measured_per_hour / self.seconds_per_hour_allowed * 100

    @property
    def look_seconds(self) -> float:
        """The watchdog's look at the current step."""
        looks = [rung.setting for rung in self.rungs[: self.level] if rung.kind == DETECTION_STALLS]
        return float(looks[-1]) if looks else LOOK_SECONDS

    @property
    def watching(self) -> str:
        """How the recorder and the worker threads are looked at for the
        current step (rule BUD-09)."""
        quieter = any(rung.kind == WATCHING_KIND for rung in self.rungs[: self.level])
        return WATCHING_QUIETER if quieter else WATCHING_EVERY_LOOK

    @property
    def outline(self) -> str:
        """How the stall outline is kept at the current step: off when the
        setting is, else timed, sampled or none (rules BUD-11, CFG-07)."""
        if not self.outline_kept:
            return OUTLINE_OFF
        modes = [rung.setting for rung in self.rungs[: self.level] if rung.kind == OUTLINE_KIND]
        return str(modes[-1]) if modes else OUTLINE_TIMED

    @property
    def automations(self) -> str:
        """How much automation timing the current step leaves."""
        modes = [rung.setting for rung in self.rungs[: self.level] if rung.kind == DETECTION_AUTOMATIONS]
        return str(modes[-1]) if modes else AUTOMATIONS_FULL

    def as_dict(self) -> dict[str, Any]:
        """The budget as it stands, for the diagnostics download."""
        used = self.used_percent
        return {
            "budget_seconds_per_hour": self.seconds_per_hour_allowed,
            "measured_over_minutes": round(self.measured_seconds / 60, 1),
            "seconds_per_hour": round(self.measured_per_hour, 3) if self.measured_per_hour is not None else None,
            "budget_used_percent": round(used, 1) if used is not None else None,
            "kept_at_full_detail": self.full_detail,
            "level": self.level,
            "ladder": [f"{rung.kind}: {rung.setting}" for rung in self.rungs],
            "look_seconds": self.look_seconds,
            "automation_timing": self.automations,
            "watching": self.watching,
            "outline": self.outline,
            "steps_today": [step.as_dict() for step in self.steps_today[-STEPS_LISTED:]],
        }

    # ------------------------------------------------- running

    @callback
    def start(self) -> None:
        """Start measuring from now; the loop watch notes the cost on
        each clock minute (rule BUD-02)."""
        if self.running:
            return
        self.running = True
        self._notes.clear()
        self._under_since = None
        self._last_change = self._clock()
        self._note()

    @callback
    def stop(self) -> None:
        """Stop measuring. The current step stays."""
        self.running = False
        self._notes.clear()
        self.measured_per_hour = None
        self.measured_seconds = 0.0

    @callback
    def restore_steps(self, steps: list[BudgetStep]) -> None:
        """Take back today's steps from the database after a restart or a
        reload, so the day's list is whole (rule BUD-07). The level
        itself starts again at full detail (rule BUD-06)."""
        self.steps_today = list(steps) + self.steps_today

    @callback
    def started_after(self, last: BudgetStep | None) -> None:
        """Record that a restart or a reload put the detection back at
        full detail, when the last step recorded had left it below
        (rules BUD-06, BUD-07). Nothing was measured for it: its cost
        is kept as none."""
        if last is None or last.level == 0 or self.level != 0:
            return
        self._keep(BudgetStep(
            dt_util.utcnow(), HAPPENED_STARTED, 0, self.look_seconds, self.automations, 0.0, 0.0,
            self.watching, self.outline,
        ))

    @callback
    def change(self, seconds_per_hour: float, full_detail: list[str], outline: bool | None = None) -> None:
        """Take new settings while running (rule BUD-10). A new budget
        is used from the next decision, at the step it stands on. A new
        choice of what keeps full detail, or the outline switched on or off,
        makes a new ladder, so the detection goes back to full detail and
        measures again from there, as at start."""
        self.seconds_per_hour_allowed = float(seconds_per_hour)
        outline = self.outline_kept if outline is None else outline
        if list(full_detail) == self.full_detail and outline == self.outline_kept:
            return
        self.full_detail = list(full_detail)
        self.outline_kept = outline
        self.rungs = ladder(self.full_detail, outline)
        was = self.level
        self.level = 0
        self._last_change = self._clock()
        self._under_since = None
        self.apply()
        if was:
            self._keep(BudgetStep(
                dt_util.utcnow(), HAPPENED_SETTINGS, 0, self.look_seconds, self.automations, 0.0, 0.0,
                self.watching, self.outline,
            ))

    @callback
    def new_day(self) -> None:
        """Start the day's list of steps again at midnight."""
        self.steps_today = []

    @callback
    def note(self) -> None:
        """Note the cost at a clock minute (rule BUD-02)."""
        if self.running:
            self._note()

    @callback
    def _note(self) -> None:
        """Note the cost, work out the measure and step if it calls for
        it (rules BUD-02, BUD-06)."""
        now = self._clock()
        self._notes.append((now, self.watch.own_processor_seconds(), self.watch.processor_seconds_by_kind()))
        while len(self._notes) > 2 and now - self._notes[1][0] >= MEASURE_SECONDS:
            self._notes.popleft()
        first_at, first_used, _ = self._notes[0]
        last_at, last_used, _ = self._notes[-1]
        self.measured_seconds = last_at - first_at
        if self.measured_seconds <= 0:
            return
        self.measured_per_hour = (last_used - first_used) / self.measured_seconds * 3600
        if self.measured_seconds < MEASURE_SECONDS:
            return
        self._decide(now)

    @callback
    def _decide(self, now: float) -> None:
        used = self.used_percent
        if used is None:
            return
        since_change = now - self._last_change if self._last_change is not None else MEASURE_SECONDS
        if used > 100:
            self._under_since = None
            if self.level < len(self.rungs):
                if since_change >= HOLD_AFTER_STEP_SECONDS:
                    self._put_next_first()
                    self._step(self.level + 1, "down", now)
            elif since_change >= HOLD_AFTER_STEP_SECONDS and (
                self._last_over_noted is None or now - self._last_over_noted >= HOLD_AFTER_STEP_SECONDS
            ):
                # Nowhere left to step: noted, at most once a measure
                # (rule BUD-07).
                self._last_over_noted = now
                self._keep(self._record("over at the last step"))
            return
        if used >= STEP_BACK_SHARE_PERCENT:
            self._under_since = None
            return
        if self._under_since is None:
            self._under_since = now
        if (
            self.level > 0
            and now - self._under_since >= STEP_BACK_AFTER_SECONDS
            and since_change >= STEP_BACK_AFTER_SECONDS
        ):
            self._step(self.level - 1, "up", now)
            self._under_since = now

    def _saving_percent(self, rung: Rung) -> float:
        """The share of the budget one step would save, from what its kind
        used over the last 15 minutes (rule BUD-03)."""
        if len(self._notes) < 2 or self.measured_seconds <= 0:
            return 0.0
        first, last = self._notes[0][2], self._notes[-1][2]
        used = last.get(rung.kind, 0.0) - first.get(rung.kind, 0.0)
        if rung.kind == DETECTION_STALLS:
            # Looking less often saves only the looks not made.
            used *= 1 - self.look_seconds / float(rung.setting)
        return max(used, 0.0) / self.measured_seconds * 3600 / self.seconds_per_hour_allowed * 100

    def _put_next_first(self) -> None:
        """Choose the next step down (rule BUD-03): of each kind's next
        step, one worth taking before one that saves almost nothing, one
        not kept at full detail before one that is, then the one that
        saves the most."""
        left = self.rungs[self.level:]
        nexts: dict[str, int] = {}
        for index, rung in enumerate(left):
            nexts.setdefault(rung.kind, index)
        if WATCHING_KIND in nexts:
            return

        def order(index: int) -> tuple[bool, bool, float, int]:
            saving = self._saving_percent(left[index])
            small = saving < SMALL_SAVING_PERCENT
            # Between two that save almost nothing, the built-in order.
            return small, not small and left[index].kind in self.full_detail, 0.0 if small else -saving, index

        chosen = min(nexts.values(), key=order)
        self.rungs = [*self.rungs[: self.level], left[chosen], *left[:chosen], *left[chosen + 1:]]

    @callback
    def _step(self, level: int, happened: str, now: float) -> None:
        """Move to a step of the ladder, make it so, and record it
        (rules BUD-04, BUD-05, BUD-07)."""
        self.level = level
        self._last_change = now
        self.apply()
        step = self._record(happened)
        self._keep(step)
        LOGGER.debug(
            "Budget: stepped %s to level %s (look %s s, automation timing %s) at %.1f%% of %s s an hour",
            happened, level, step.look_seconds, step.automations, step.used_percent, self.seconds_per_hour_allowed,
        )

    @callback
    def apply(self) -> None:
        """Set the watchdog's look, the automation timing and the stall
        outline for the current step."""
        look = self.look_seconds
        self.watch.watchdog.look_seconds = None if look == LOOK_SECONDS else look
        self.watch.watchdog.quieter = self.watching == WATCHING_QUIETER
        self.watch.automations.set_mode(self.automations)
        self.watch.set_outline(self.outline)

    def _record(self, happened: str) -> BudgetStep:
        return BudgetStep(
            dt_util.utcnow(), happened, self.level, self.look_seconds, self.automations,
            self.measured_per_hour or 0.0, self.used_percent or 0.0, self.watching, self.outline,
        )

    @callback
    def _keep(self, step: BudgetStep) -> None:
        self.steps_today.append(step)
        self.unwritten.append(step)
        async_dispatcher_send(self.watch.hass, SIGNAL_UPDATED)
