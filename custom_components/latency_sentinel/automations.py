# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/automations.py, Version: 0.0.3 (2026-12-03)

"""Late automations: each run timed in stages and judged against its own
normal.

Home Assistant already times each automation run for its trace: the
moment it was triggered, each step and the moment it finished. Latency
Sentinel reads those times after the run has finished, so it adds no
work to the run itself and none to an automation it is not told about
(rule AUTO-01). It hears of a run from the event Home Assistant fires
as the run's actions start, and reads its trace on a timer that runs
only while a run is waiting to be read (rule AUTO-02).

Time an automation spends waiting on purpose, a delay or a wait, is
not counted against it (rule AUTO-04). What is left is its own time,
judged against the same automation's normal (rule AUTO-05).
"""

from __future__ import annotations

import statistics
import time
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .const import LOGGER, SIGNAL_LATE_AUTOMATION

if TYPE_CHECKING:
    from .loop_watch import Stall

# Home Assistant's own names; a test checks them against each harness.
EVENT_AUTOMATION_TRIGGERED = "automation_triggered"
TRACE_DATA = "trace"

# A finished run is read this long after its actions start, and again
# each this long while it runs (rule AUTO-02).
READ_AFTER_SECONDS = 5.0
# A run is read only once it has been finished this long, so a stall
# that ended with it has been recorded first (rule AUTO-08).
SETTLED_SECONDS = 1.0
# A run still going after this long is let go: a run that long is a
# wait, not a delay to be judged (rule AUTO-02).
LONGEST_RUN_KEPT_SECONDS = 6 * 3600
# At most this many runs wait to be read at once (rule AUTO-02).
RUNS_WAITING_AT_MOST = 500

# The normal: the middle of this many of the automation's recent runs,
# once it has at least the fewest (rule AUTO-05).
RUNS_FOR_NORMAL = 30
FEWEST_RUNS_FOR_NORMAL = 10
# Late: at least three times its normal and at least half a second over
# it (rule AUTO-05).
LATE_TIMES_NORMAL = 3.0
LATE_SECONDS_OVER_NORMAL = 0.5

# Late runs listed in the diagnostics each day (rule AUTO-07).
LATE_RUNS_KEPT_PER_DAY = 100

# Steps that wait on purpose (rule AUTO-04).
WAIT_STEPS = ("delay", "wait_template", "wait_for_trigger")
CONTAINER_STEPS = ("choose", "if", "repeat", "parallel", "sequence", "then", "else", "default")


@dataclass(slots=True)
class Step:
    """The slowest step of a run: where it is and what it was."""

    path: str
    kind: str
    seconds: float


@dataclass(slots=True)
class AutomationRun:
    """One finished run, timed in stages (rule AUTO-03)."""

    entity_id: str
    name: str
    started: datetime
    trigger_seconds: float | None
    conditions_seconds: float
    actions_seconds: float
    waiting_seconds: float
    own_seconds: float
    slowest: Step | None
    normal_seconds: float | None = None
    late: bool = False
    held_up_by: list[str] = field(default_factory=list)

    @property
    def local_date(self) -> str:
        """The day the run started, in Home Assistant's own time zone."""
        return dt_util.as_local(self.started).date().isoformat()

    def as_dict(self) -> dict[str, Any]:
        """The run, for the diagnostics and the sensor."""
        return {
            "automation": self.entity_id,
            "name": self.name,
            "started_utc": self.started.isoformat(),
            "own_seconds": round(self.own_seconds, 4),
            "normal_seconds": None if self.normal_seconds is None else round(self.normal_seconds, 4),
            "late": self.late,
            "stages": {
                "trigger_to_start": None if self.trigger_seconds is None else round(self.trigger_seconds, 4),
                "conditions": round(self.conditions_seconds, 4),
                "actions": round(self.actions_seconds, 4),
                "waiting_on_purpose": round(self.waiting_seconds, 4),
            },
            "slowest_step": None
            if self.slowest is None
            else {"path": self.slowest.path, "kind": self.slowest.kind, "seconds": round(self.slowest.seconds, 4)},
            "held_up_by": self.held_up_by,
        }


@dataclass(slots=True)
class _Waiting:
    key: str
    run_id: str | None
    context_id: str
    entity_id: str
    name: str
    actions_started: datetime
    noted: float


class AutomationWatch:
    """Hears each automation run start, reads its trace once finished."""

    def __init__(self, hass: HomeAssistant, stalls: Any) -> None:
        """Hold Home Assistant and where today's stalls are kept."""
        self.hass = hass
        self._stalls = stalls
        self._waiting: dict[str, _Waiting] = {}
        self._normals: dict[str, deque[float]] = {}
        self._unsub_event: CALLBACK_TYPE | None = None
        self._unsub_read: CALLBACK_TYPE | None = None
        self.runs_today = 0
        self.late_today = 0
        self.late_runs: list[AutomationRun] = []
        self.slowest_today: AutomationRun | None = None
        self.unwritten: list[AutomationRun] = []
        self.runs_read = 0
        self.runs_let_go = 0
        self.processor_seconds = 0.0

    @property
    def watching(self) -> bool:
        """Whether runs are being heard."""
        return self._unsub_event is not None

    @callback
    def start(self) -> None:
        """Listen for runs (rule AUTO-02)."""
        if self.watching:
            return
        self._unsub_event = self.hass.bus.async_listen(EVENT_AUTOMATION_TRIGGERED, self._actions_started)

    @callback
    def stop(self) -> None:
        """Stop listening and drop the runs waiting to be read."""
        if self._unsub_event is not None:
            self._unsub_event()
            self._unsub_event = None
        if self._unsub_read is not None:
            self._unsub_read()
            self._unsub_read = None
        self._waiting.clear()

    @callback
    def new_day(self) -> None:
        """Start the day's counts again at midnight (rule AUTO-07)."""
        self.runs_today = 0
        self.late_today = 0
        self.late_runs = []
        self.slowest_today = None

    def restore(self, normals: dict[str, list[float]], today: Iterable[AutomationRun]) -> None:
        """Take the normals and today's runs back from the database
        (rule AUTO-06)."""
        for entity_id, seconds in normals.items():
            self._normals[entity_id] = deque(seconds[-RUNS_FOR_NORMAL:], maxlen=RUNS_FOR_NORMAL)
        for run in today:
            self._count(run)

    # ------------------------------------------------------- hearing runs

    @callback
    def _actions_started(self, event: Event) -> None:
        """Note a run whose actions have just started. An automation
        with no id keeps no trace and is passed over (rule AUTO-01)."""
        started = time.perf_counter()
        data = event.data
        entity_id = str(data.get("entity_id", ""))
        item_id = data.get("item_id")
        if not item_id:
            # Before Home Assistant 2026.11 the event named the entity
            # only; its id is the automation's id.
            entry = er.async_get(self.hass).async_get(entity_id)
            item_id = entry.unique_id if entry is not None else None
        if item_id and len(self._waiting) < RUNS_WAITING_AT_MOST:
            self._waiting[event.context.id] = _Waiting(
                f"automation.{item_id}",
                data.get("run_id"),
                event.context.id,
                entity_id,
                str(data.get("name", "")),
                event.time_fired,
                time.monotonic(),
            )
            if self._unsub_read is None:
                self._unsub_read = async_call_later(self.hass, READ_AFTER_SECONDS, self._read_finished)
        self.processor_seconds += time.perf_counter() - started

    @callback
    def _read_finished(self, now: datetime | None = None) -> None:
        """Read each finished run's trace; come back while any is still
        running (rule AUTO-02)."""
        self._unsub_read = None
        started = time.perf_counter()
        traces = self.hass.data.get(TRACE_DATA) or {}
        late = False
        for wait_id, waiting in list(self._waiting.items()):
            trace = _find_trace(traces, waiting)
            if trace is None:
                # Its trace was let go before it could be read.
                del self._waiting[wait_id]
                self.runs_let_go += 1
                continue
            short = trace.as_short_dict()
            finished = short.get("timestamp", {}).get("finish")
            if short.get("state") != "stopped" or (
                finished is not None and (dt_util.utcnow() - finished).total_seconds() < SETTLED_SECONDS
            ):
                if time.monotonic() - waiting.noted > LONGEST_RUN_KEPT_SECONDS:
                    del self._waiting[wait_id]
                    self.runs_let_go += 1
                continue
            del self._waiting[wait_id]
            try:
                run = measure(waiting, trace, short)
            except Exception:  # noqa: BLE001 - a trace Home Assistant changed must never stop the watch
                LOGGER.debug("Could not read the trace of %s", waiting.entity_id, exc_info=True)
                self.runs_let_go += 1
                continue
            if run is not None:
                self._judge(run)
                late = late or run.late
        if self._waiting:
            self._unsub_read = async_call_later(self.hass, READ_AFTER_SECONDS, self._read_finished)
        self.processor_seconds += time.perf_counter() - started
        if late:
            async_dispatcher_send(self.hass, SIGNAL_LATE_AUTOMATION)

    # ------------------------------------------------------------ judging

    def _judge(self, run: AutomationRun) -> None:
        """Judge a run against its own normal, then add it to the normal
        (rule AUTO-05), and name any stall that held it up (rule AUTO-08)."""
        history = self._normals.setdefault(run.entity_id, deque(maxlen=RUNS_FOR_NORMAL))
        if len(history) >= FEWEST_RUNS_FOR_NORMAL:
            normal = statistics.median(history)
            run.normal_seconds = normal
            run.late = run.own_seconds >= max(normal * LATE_TIMES_NORMAL, normal + LATE_SECONDS_OVER_NORMAL)
        history.append(run.own_seconds)
        run.held_up_by = stalls_during(self._stalls(), run)
        self.runs_read += 1
        self._count(run)
        self.unwritten.append(run)

    def _count(self, run: AutomationRun) -> None:
        self.runs_today += 1
        if self.slowest_today is None or run.own_seconds > self.slowest_today.own_seconds:
            self.slowest_today = run
        if run.late:
            self.late_today += 1
            if len(self.late_runs) < LATE_RUNS_KEPT_PER_DAY:
                self.late_runs.append(run)

    @property
    def last_late(self) -> AutomationRun | None:
        """Today's most recent late run."""
        return self.late_runs[-1] if self.late_runs else None

    def summary(self) -> dict[str, Any]:
        """For the diagnostics (rule AUTO-07)."""
        return {
            "watching": self.watching,
            "runs_today": self.runs_today,
            "late_today": self.late_today,
            "automations_with_a_normal": sum(
                1 for history in self._normals.values() if len(history) >= FEWEST_RUNS_FOR_NORMAL
            ),
            "waiting_to_be_read": len(self._waiting),
            "runs_let_go": self.runs_let_go,
            "slowest_today": None if self.slowest_today is None else self.slowest_today.as_dict(),
            "late_runs": {
                "listed": len(self.late_runs),
                "kept_at_most": LATE_RUNS_KEPT_PER_DAY,
                "runs": [run.as_dict() for run in self.late_runs],
            },
        }


# --------------------------------------------------------- reading a trace


def _find_trace(traces: Any, waiting: _Waiting) -> Any:
    """The run's trace: by its run id, or, before Home Assistant 2026.11
    named it, by the context the run shares with its trace."""
    bucket = traces.get(waiting.key)
    if bucket is None:
        return None
    runs = getattr(bucket, "runs", bucket)
    if waiting.run_id is not None:
        return runs.get(waiting.run_id)
    for trace in reversed(list(runs.values())):
        if trace.context.id == waiting.context_id:
            return trace
    return None


def measure(waiting: _Waiting, trace: Any, short: dict[str, Any]) -> AutomationRun | None:
    """Time one finished run in stages from its trace (rule AUTO-03)."""
    started: datetime = short["timestamp"]["start"]
    finished: datetime | None = short["timestamp"]["finish"]
    if finished is None:
        return None
    elements = sorted(_elements(trace), key=lambda item: item[0])
    trigger_seconds = None
    steps: list[tuple[datetime, str]] = []
    for stamp, path, element in elements:
        if path.startswith("trigger"):
            source = _trigger_time(element)
            if source is not None and started >= source:
                trigger_seconds = (started - source).total_seconds()
        elif path.startswith("action/"):
            steps.append((stamp, path))
    actions_started = max(waiting.actions_started, started)
    conditions_seconds = (actions_started - started).total_seconds()
    actions_seconds = max((finished - actions_started).total_seconds(), 0.0)
    config = getattr(trace, "_config", None) or {}
    waiting_seconds = 0.0
    slowest: Step | None = None
    for index, (stamp, path) in enumerate(steps):
        until = steps[index + 1][0] if index + 1 < len(steps) else finished
        seconds = max((until - stamp).total_seconds(), 0.0)
        kind = step_kind(config, path)
        if kind == "wait":
            waiting_seconds += seconds
        elif kind != "group" and (slowest is None or seconds > slowest.seconds):
            slowest = Step(path, kind, seconds)
    waiting_seconds = min(waiting_seconds, actions_seconds)
    own = (trigger_seconds or 0.0) + conditions_seconds + actions_seconds - waiting_seconds
    return AutomationRun(
        waiting.entity_id,
        waiting.name,
        started,
        trigger_seconds,
        conditions_seconds,
        actions_seconds,
        waiting_seconds,
        own,
        slowest,
    )


def _elements(trace: Any) -> Iterable[tuple[datetime, str, Any]]:
    steps = getattr(trace, "_trace", None) or {}
    for elements in steps.values():
        for element in elements:
            stamp = getattr(element, "_timestamp", None)
            if stamp is None:
                stamp = element.as_dict()["timestamp"]
            yield stamp, element.path, element


def _trigger_time(element: Any) -> datetime | None:
    """When the change that triggered the run happened: a state change or
    an event. A trigger that waits on purpose, `for:` a while, or one with
    no change behind it, such as a time, has none (rule AUTO-03)."""
    variables = getattr(element, "_variables", None) or {}
    trigger = variables.get("trigger")
    if not isinstance(trigger, dict) or trigger.get("for"):
        return None
    to_state = trigger.get("to_state")
    if isinstance(to_state, State):
        return to_state.last_updated
    event = trigger.get("event")
    if isinstance(event, Event):
        return event.time_fired
    return None


def step_kind(config: dict[str, Any], path: str) -> str:
    """What a step in the trace was, read from the automation's own
    configuration: a wait on purpose, a command, a group of other steps,
    or another step (rule AUTO-04)."""
    node: Any = config.get("actions", config.get("action"))
    for part in path.split("/")[1:]:
        if isinstance(node, list):
            if not part.isdigit() or int(part) >= len(node):
                return "step"
            node = node[int(part)]
        elif isinstance(node, dict):
            node = node.get(part, node.get(f"{part}s"))
        else:
            return "step"
    if isinstance(node, list):
        return "group"
    if not isinstance(node, dict):
        return "step"
    if any(key in node for key in WAIT_STEPS):
        return "wait"
    service = node.get("action", node.get("service"))
    if isinstance(service, str):
        return service
    if any(key in node for key in CONTAINER_STEPS):
        return "group"
    return "step"


def stalls_during(stalls: Iterable[Stall], run: AutomationRun) -> list[str]:
    """The integrations whose stalls overlapped the run's own time
    (rule AUTO-08)."""
    began = run.started - timedelta(seconds=run.trigger_seconds or 0.0)
    ended = run.started + timedelta(seconds=run.conditions_seconds + run.actions_seconds)
    names: list[str] = []
    for stall in stalls:
        stall_began = stall.ended - timedelta(seconds=stall.seconds)
        if stall_began <= ended and stall.ended >= began:
            name = stall.cause.integration or "unknown"
            if name not in names:
                names.append(name)
    return names
