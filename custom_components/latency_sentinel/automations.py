# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/automations.py, Version: 0.1.0 (2026-12-24), build 3

"""Automations delayed or delaying: each run timed in stages, and the
stalls during it named, as holding it up or as caused by it.

Home Assistant already times each automation run for its trace: the
moment it was triggered, each step and the moment it finished. Latency
Sentinel reads those times after the run has finished, so it adds no
work to the run itself and none to an automation it is not told about
(rule AUTO-01). It hears of a run from the event Home Assistant fires
as the run's actions start, and reads its trace on a timer that runs
only while a run is waiting to be read (rule AUTO-02).

Time an automation spends waiting on purpose, a delay or a wait, is
not counted against it (rule AUTO-04). What is left is its own time,
kept beside the same automation's normal (rule AUTO-05). A stall during
that time either delayed the run, or was caused by the run's own steps
(rule AUTO-08).

A script is timed the same way, on its own. When an automation called
it and waited for it, the script's run is also part of the
automation's: it ends the automation's step, its waits are the
automation's waits, and its steps are the automation's steps when a
stall is judged (rule AUTO-09).
"""

from __future__ import annotations

import contextlib
import itertools
import statistics
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import cmp_to_key
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import entity_sources
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .cause import why_of
from .timers import EARLIEST_SECONDS, ClockReader, clock_due, timer_due
from .const import (
    AUTOMATIONS_FULL,
    AUTOMATIONS_PAUSED,
    AUTOMATIONS_STALLED_ONLY,
    LOGGER,
    SIGNAL_AUTOMATION_STALLED,
)

if TYPE_CHECKING:
    from .loop_watch import Stall

# Home Assistant's own names; a test checks them against each harness.
EVENT_AUTOMATION_TRIGGERED = "automation_triggered"
EVENT_SCRIPT_STARTED = "script_started"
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
# An automation with no id keeps no trace: a command sent up to this long
# after its run started is still taken as its, and this many of its runs
# are remembered (rule LOOP-19).
NO_ID_RUN_SECONDS = 600
NO_ID_RUNS_KEPT = 50
# At most this many runs wait to be read at once (rule AUTO-02).
RUNS_WAITING_AT_MOST = 500

# The normal: the middle of this many of the automation's recent runs,
# once it has at least the fewest (rule AUTO-05).
RUNS_FOR_NORMAL = 30
FEWEST_RUNS_FOR_NORMAL = 10

# Runs delayed or delaying listed in the diagnostics each day
# (rule AUTO-07).
STALLED_RUNS_KEPT_PER_DAY = 100

# A stall in these names the run's own machinery: its templates and
# conditions, or the script it is (rule AUTO-08).
OWN_CODE = ("automation", "script")

# The longest steps kept for each run (rule AUTO-03).
SLOWEST_STEPS_KEPT = 3

# Runs kept after they are written, for a command counted late.
RECENT_RUNS_KEPT = 50
# The finishes kept for each queued automation and script.
FINISHES_KEPT = 50
# A clock moved by more than this while a run went on was put right, not
# drifting: this many seconds, and this share of the time since.
CLOCK_MOVED_SECONDS = 1.0
CLOCK_DRIFT_SHARE = 0.001
# Script runs kept to be tied to the run that called them (rule AUTO-09).
SCRIPT_RUNS_KEPT = 50

# Steps that wait on purpose (rule AUTO-04).
WAIT_STEPS = ("delay", "wait_template", "wait_for_trigger")
# Actions that speak an announcement: a run waits for the voice, so its
# time is left out of the run's own, as a wait is (rule AUTO-04). Any
# text-to-speech action, and a voice assistant's announcement or question.
SPEAKING_DOMAIN = "tts"
SPEAKING_ACTIONS = frozenset({"assist_satellite.announce", "assist_satellite.start_conversation"})


def speaks(kind: str) -> bool:
    """Whether a step's action speaks an announcement."""
    return kind.split(".", 1)[0] == SPEAKING_DOMAIN or kind in SPEAKING_ACTIONS
# A queued run's wait for its own previous run, kept among its steps; the
# trace has no step for it (rule AUTO-12).
QUEUED = "queued"
# A wait shorter than this is not named, and one this long is always
# kept among the steps and has its run shown on Automations.
QUEUE_NAMED_SECONDS = 0.01
QUEUE_SHOWN_SECONDS = 0.5
CONTAINER_STEPS = ("choose", "if", "repeat", "parallel", "sequence", "then", "else", "default")


@dataclass(slots=True)
class Step:
    """The slowest step of a run: where it is and what it was."""

    path: str
    kind: str
    seconds: float
    # True when the step was the last of a branch of `parallel`: its end
    # is known only as the end of the whole block (rule AUTO-04).
    at_most: bool = False
    # For a script the run waited on: the script's own slowest step
    # (rule AUTO-09).
    inside: Step | None = None

    def as_dict(self) -> dict[str, Any]:
        """The step, for the diagnostics."""
        found: dict[str, Any] = {
            "path": self.path,
            "kind": self.kind,
            "seconds": round(self.seconds, 4),
            "at_most": self.at_most,
        }
        if self.inside is not None:
            found["inside"] = self.inside.as_dict()
        return found


@dataclass(slots=True)
class AutomationRun:
    """One finished run of an automation or a script, timed in stages
    (rules AUTO-03, AUTO-09)."""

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
    delayed_by: list[str] = field(default_factory=list)
    delaying: list[str] = field(default_factory=list)
    kind: str = "automation"
    # The automation or script that called this script and waited for it.
    called_by: str | None = None
    context_id: str = field(default="", repr=False)
    finished: datetime | None = field(default=None, repr=False)
    # The longest steps, longest first; the first is `slowest`.
    slowest_steps: list[Step] = field(default_factory=list)
    # The run's due moment is known only to be no earlier than the
    # trigger to start says: Home Assistant's own timer could not be read
    # (rule AUTO-10).
    trigger_at_most: bool = False
    # Read from the trace, used to judge the stalls, not kept: each
    # working step with its integrations, and the stretches when the
    # run only waited on purpose.
    working: list[tuple[datetime, datetime, frozenset[str]]] = field(default_factory=list, repr=False)
    waiting_only: list[tuple[datetime, datetime]] = field(default_factory=list, repr=False)
    # Of the working steps, the stretches whose end the trace says.
    busy: list[tuple[datetime, datetime]] = field(default_factory=list, repr=False)
    # What set it off, in Home Assistant's own words ("state of
    # binary_sensor.hall_motion"); empty for a script or when not said
    # (rule AUTO-11).
    trigger: str = ""
    # Each stall that fell in the run's own time: whose it was, what it
    # was working on, why, for how long, at which step, and whether the
    # run's own step caused it (rule AUTO-11).
    held: list[dict[str, Any]] = field(default_factory=list)
    # Read from the trace, not kept: each working step's span and name.
    working_steps: list[tuple[datetime, datetime, str]] = field(default_factory=list, repr=False)

    @property
    def stalled(self) -> bool:
        """Delayed by a stall, or the cause of one (rule AUTO-08)."""
        return bool(self.delayed_by or self.delaying)

    @property
    def queued_seconds(self) -> float:
        """How long it waited for its own previous run to finish (rule
        AUTO-12)."""
        return sum(step.seconds for step in self.slowest_steps if step.kind == QUEUED)

    @property
    def queued(self) -> bool:
        """Whether that wait was long enough to show."""
        return self.queued_seconds >= QUEUE_SHOWN_SECONDS

    @property
    def local_date(self) -> str:
        """The day the run started, in Home Assistant's own time zone."""
        return dt_util.as_local(self.started).date().isoformat()

    def as_dict(self) -> dict[str, Any]:
        """The run, for the diagnostics and the sensor."""
        found: dict[str, Any] = {
            "automation": self.entity_id,
            "kind": self.kind,
            "name": self.name,
            "started_utc": self.started.isoformat(),
            "own_seconds": round(self.own_seconds, 4),
            "normal_seconds": None if self.normal_seconds is None else round(self.normal_seconds, 4),
            "stages": {
                "trigger_to_start": None if self.trigger_seconds is None else round(self.trigger_seconds, 4),
                "trigger_to_start_at_most": self.trigger_at_most,
                "conditions": round(self.conditions_seconds, 4),
                "actions": round(self.actions_seconds, 4),
                "waiting_on_purpose": round(max(self.waiting_seconds - self.queued_seconds, 0.0), 4),
                "waiting_for_its_previous_run": round(self.queued_seconds, 4),
            },
            "slowest_step": None if self.slowest is None else self.slowest.as_dict(),
            "slowest_steps": [step.as_dict() for step in self.slowest_steps],
            "delayed_by": self.delayed_by,
            "delaying": self.delaying,
            "trigger": self.trigger,
            "held": self.held,
        }
        if self.called_by is not None:
            found["called_by"] = self.called_by
        return found


@dataclass(slots=True)
class _Waiting:
    kind: str
    key: str
    run_id: str | None
    context_id: str
    entity_id: str
    name: str
    actions_started: datetime
    noted: float
    # What set the run off, as Home Assistant says it (rule AUTO-11).
    source: str = ""
    # Its trace, held from the run's start: Home Assistant keeps only the
    # last few of each automation (rule AUTO-02).
    trace: Any = None
    # Home Assistant's clock less the machine's own when the run was
    # heard, to tell when the clock was moved (rule AUTO-13).
    clock_ahead: float = 0.0


class AutomationWatch:
    """Hears each automation and script run start, reads its trace once
    finished."""

    def __init__(self, hass: HomeAssistant, stalls: Any) -> None:
        """Hold Home Assistant and where today's stalls are kept."""
        self.hass = hass
        self._stalls = stalls
        self._waiting: dict[int, _Waiting] = {}
        self._numbers = itertools.count()
        # When the last runs of each queued automation and script started
        # and finished, for the runs in line behind them (rule AUTO-12).
        self._finishes: dict[str, deque[tuple[datetime, datetime]]] = {}
        # The last runs counted, written or not: a command may be counted
        # after its run has gone to the file (rule LOOP-16).
        self._recent: deque[AutomationRun] = deque(maxlen=RECENT_RUNS_KEPT)
        # Runs of automations with no id, briefly, and which they are
        # (rule LOOP-19).
        self._no_id_runs: deque[tuple[str, str, datetime]] = deque(maxlen=NO_ID_RUNS_KEPT)
        self._no_id: set[str] = set()
        self._normals: dict[str, deque[float]] = {}
        self._unsub_events: list[CALLBACK_TYPE] = []
        self._scripts: deque[AutomationRun] = deque(maxlen=SCRIPT_RUNS_KEPT)
        # Home Assistant's own clock timers, read once a clock trigger's run
        # has finished (rule AUTO-10).
        self._clock = ClockReader(hass)
        # Script runs whose caller is still to be read: counted and kept
        # once it is known whether a run waited on them (rule AUTO-09).
        self._pending: list[AutomationRun] = []
        self._unsub_read: CALLBACK_TYPE | None = None
        self.runs_today = 0
        self.scripts_today = 0
        self.stalled_today = 0
        self.stalled_runs: list[AutomationRun] = []
        self.slowest_today: AutomationRun | None = None
        self.unwritten: list[AutomationRun] = []
        # Told as each run is kept, so an open dashboard can light Refresh
        # (rule DASH-10).
        self.on_kept: Callable[[], None] | None = None
        # Each run kept, for the alerts (rule NOTE-05).
        self.on_alert: Callable[[AutomationRun], None] | None = None
        # Told each run as it is read, with its working steps, so the
        # commands it sent can be given their step (rule LOOP-19).
        self.on_steps: Callable[[AutomationRun], None] | None = None
        self.runs_read = 0
        self.runs_let_go = 0
        self.runs_clock_moved = 0
        self.processor_seconds = 0.0
        # How much of the timing the budget leaves (rule BUD-05): every
        # run, only runs a stall touched, or none.
        self.mode = AUTOMATIONS_FULL
        self.runs_passed_over = 0
        self._wanted = False

    @property
    def watching(self) -> bool:
        """Whether runs are being heard."""
        return bool(self._unsub_events)

    @callback
    def start(self) -> None:
        """Listen for runs (rule AUTO-02), unless the budget has paused
        the timing (rule BUD-05)."""
        self._wanted = True
        self._listen()

    @callback
    def stop(self) -> None:
        """Stop listening and drop the runs waiting to be read."""
        self._wanted = False
        self._stop_listening()

    @callback
    def set_mode(self, mode: str) -> None:
        """Time every run, only the runs a stall touched, or none, as the
        budget asks (rule BUD-05)."""
        self.mode = mode
        if mode == AUTOMATIONS_PAUSED:
            self._stop_listening()
        elif self._wanted:
            self._listen()

    @callback
    def _listen(self) -> None:
        if self.watching or self.mode == AUTOMATIONS_PAUSED:
            return
        self._unsub_events = [
            self.hass.bus.async_listen(EVENT_AUTOMATION_TRIGGERED, self._actions_started),
            self.hass.bus.async_listen(EVENT_SCRIPT_STARTED, self._actions_started),
        ]

    @callback
    def _stop_listening(self) -> None:
        for unsub in self._unsub_events:
            unsub()
        self._unsub_events = []
        if self._unsub_read is not None:
            self._unsub_read()
            self._unsub_read = None
        self._waiting.clear()
        self._finishes.clear()
        self._scripts.clear()
        self._pending.clear()

    @callback
    def new_day(self) -> None:
        """Start the day's counts again at midnight (rule AUTO-07)."""
        self.runs_today = 0
        self.scripts_today = 0
        self.stalled_today = 0
        self.stalled_runs = []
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
        kind = "script" if event.event_type == EVENT_SCRIPT_STARTED else "automation"
        data = event.data
        entity_id = str(data.get("entity_id", ""))
        item_id = data.get("item_id")
        if not item_id:
            # Before Home Assistant 2026.11 the event named the entity
            # only; its id is the automation's or the script's id.
            entry = er.async_get(self.hass).async_get(entity_id)
            item_id = entry.unique_id if entry is not None else None
        if not item_id and kind == "automation" and entity_id:
            # It keeps no trace, so it cannot be timed, but a command it
            # sends still names it (rule LOOP-19).
            self._no_id_runs.append((event.context.id, entity_id, event.time_fired))
            self._no_id.add(entity_id)
        if item_id and len(self._waiting) < RUNS_WAITING_AT_MOST:
            waiting = _Waiting(
                kind,
                f"{kind}.{item_id}",
                data.get("run_id"),
                event.context.id,
                entity_id,
                str(data.get("name", "")),
                event.time_fired,
                time.monotonic(),
                str(data.get("source") or ""),
                clock_ahead=_clock_ahead(),
            )
            waiting.trace = _find_trace(self.hass.data.get(TRACE_DATA) or {}, waiting)
            # Numbered, since one run can call the same script many times.
            self._waiting[next(self._numbers)] = waiting
            if self._unsub_read is None:
                self._unsub_read = async_call_later(self.hass, READ_AFTER_SECONDS, self._read_finished)
        self.processor_seconds += time.perf_counter() - started

    @callback
    def _note_finishes(self) -> None:
        """Note when each queued run waiting to be read started and
        finished, before any is read: they are read latest first, and a
        burst outlasts the traces Home Assistant keeps (rule AUTO-12)."""
        for waiting in self._waiting.values():
            if waiting.trace is None or not _is_queued(waiting.trace):
                continue
            when = waiting.trace.as_short_dict().get("timestamp", {})
            span = (when.get("start"), when.get("finish"))
            kept = self._finishes.setdefault(waiting.key, deque(maxlen=FINISHES_KEPT))
            if span[1] is not None and span not in kept:
                kept.append(span)

    @callback
    def _read_finished(self, now: datetime | None = None) -> None:
        """Read each finished run's trace; come back while any is still
        running (rule AUTO-02)."""
        self._unsub_read = None
        started = time.perf_counter()
        traces = self.hass.data.get(TRACE_DATA) or {}
        stalled = False
        self._note_finishes()
        # The latest started first: a script an automation waited on has
        # been read by the time the automation is (rule AUTO-09).
        for wait_id, waiting in sorted(self._waiting.items(), key=lambda item: -item[1].noted):
            trace = _find_trace(traces, waiting)
            if trace is None:
                # Its trace was let go before it could be read.
                del self._waiting[wait_id]
                self.runs_let_go += 1
                continue
            short = trace.as_short_dict()
            if short.get("state") == "stopped" and _clock_moved(waiting):
                # Its times are by a clock that was moved meanwhile, and
                # say nothing true (rule AUTO-13).
                del self._waiting[wait_id]
                self.runs_clock_moved += 1
                continue
            finished = short.get("timestamp", {}).get("finish")
            if short.get("state") != "stopped" or (
                finished is not None and (dt_util.utcnow() - finished).total_seconds() < SETTLED_SECONDS
            ):
                if time.monotonic() - waiting.noted > LONGEST_RUN_KEPT_SECONDS:
                    del self._waiting[wait_id]
                    self.runs_let_go += 1
                continue
            del self._waiting[wait_id]
            if self.mode == AUTOMATIONS_STALLED_ONLY and not _touched_by_a_stall(
                self._stalls(), waiting.actions_started, finished or dt_util.utcnow()
            ):
                # The budget leaves only the runs a stall touched
                # (rule BUD-05).
                self.runs_passed_over += 1
                continue
            try:
                run = measure(
                    waiting, trace, short, self._scripts, self._clock, entity_sources(self.hass),
                    _previous_finishes(traces, waiting, trace, short, self._finishes.get(waiting.key, ())),
                )
            except Exception:  # noqa: BLE001 - a trace Home Assistant changed must never stop the watch
                LOGGER.debug("Could not read the trace of %s", waiting.entity_id, exc_info=True)
                self.runs_let_go += 1
                continue
            if run is not None:
                self._judge(run)
                if run.kind == "script":
                    self._scripts.append(run)
                self._pending.append(run)
        # A run is settled once no run under its context waits to be read.
        waiting_contexts = {waiting.context_id for waiting in self._waiting.values()}
        for run in list(self._pending):
            if run.context_id not in waiting_contexts:
                self._pending.remove(run)
                self._keep(run)
                stalled = stalled or (run.stalled and run.called_by is None)
        if self._waiting:
            self._unsub_read = async_call_later(self.hass, READ_AFTER_SECONDS, self._read_finished)
        self.processor_seconds += time.perf_counter() - started
        if stalled:
            async_dispatcher_send(self.hass, SIGNAL_AUTOMATION_STALLED)

    def started_by(self, context_id: str, sent: datetime, leeway: float = 0.0) -> str | None:
        """The automation or script whose run has this context and was
        running when a command was sent, if one is waiting to be read or
        not yet written: who sent it (rule LOOP-16). A script an
        automation called shares its context; of the runs running then,
        the one that started last is the innermost, the one that sent it.
        A run that had already finished cannot have sent it. A run that
        started within the leeway after it can, the two clocks being read
        a moment apart, but only when no run had started before it: a
        script started straight after a command did not send it."""
        found = self._latest(context_id, sent, sent)
        if found is None and leeway > 0:
            found = self._latest(context_id, sent + timedelta(seconds=leeway), sent)
        if found is None:
            found = self._no_id_sender(context_id, sent + timedelta(seconds=leeway))
        return found

    def _no_id_sender(self, context_id: str, started_by_then: datetime) -> str | None:
        """The automation with no id whose run has this context and had
        started by then, the latest started (rule LOOP-19). It keeps no
        trace, so when it finished is not known: a run started more than
        NO_ID_RUN_SECONDS before is not counted."""
        for heard_context, entity_id, started in reversed(self._no_id_runs):
            if heard_context != context_id or started > started_by_then:
                continue
            if (started_by_then - started).total_seconds() > NO_ID_RUN_SECONDS:
                return None
            return entity_id
        return None

    def has_no_id(self, entity_id: str) -> bool:
        """Whether this automation was heard to run with no id."""
        return entity_id in self._no_id

    def source_of(self, context_id: str, entity_id: str) -> str:
        """What set off this context's run of this automation, as Home
        Assistant said it; empty when not known (rule AUTO-11)."""
        for waiting in self._waiting.values():
            if waiting.context_id == context_id and waiting.entity_id == entity_id:
                return waiting.source
        for run in (*self._pending, *reversed(self.unwritten), *reversed(self._recent)):
            if run.context_id == context_id and run.entity_id == entity_id:
                return run.trigger
        return ""

    def _latest(self, context_id: str, started_by_then: datetime, sent: datetime) -> str | None:
        """Of this context's runs that had started by then and had not
        finished before the command was sent, the one that started last."""
        found: tuple[datetime, str] | None = None
        traces = self.hass.data.get(TRACE_DATA) or {}
        for waiting in self._waiting.values():
            if (
                waiting.context_id != context_id or waiting.actions_started > started_by_then
                or (found is not None and waiting.actions_started <= found[0])
            ):
                continue
            trace = _find_trace(traces, waiting)
            finished = trace.as_short_dict().get("timestamp", {}).get("finish") if trace is not None else None
            if finished is not None and finished < sent:
                continue
            found = (waiting.actions_started, waiting.entity_id)
        if found is not None:
            return found[1]
        for run in (*self._pending, *reversed(self.unwritten), *reversed(self._recent)):
            if (
                run.context_id != context_id or run.started > started_by_then
                or (found is not None and run.started <= found[0])
            ):
                continue
            if run.started + timedelta(seconds=run.conditions_seconds + run.actions_seconds) < sent:
                continue
            found = (run.started, run.entity_id)
        return found[1] if found is not None else None

    # ------------------------------------------------------------ judging

    def _judge(self, run: AutomationRun) -> None:
        """Keep the run's normal beside it, then add the run to the
        normal (rule AUTO-05), and name the stalls during it, as delaying
        it or caused by it (rule AUTO-08)."""
        history = self._normals.setdefault(run.entity_id, deque(maxlen=RUNS_FOR_NORMAL))
        if len(history) >= FEWEST_RUNS_FOR_NORMAL:
            run.normal_seconds = statistics.median(history)
        history.append(run.own_seconds)
        stalls = list(self._stalls())
        run.delayed_by, run.delaying = stalls_during(stalls, run)
        run.held = held_during(stalls, run)
        self.runs_read += 1

    def _keep(self, run: AutomationRun) -> None:
        """Count the run and put it in line for the database."""
        self._count(run)
        self.unwritten.append(run)
        self._recent.append(run)
        if self.on_alert is not None:
            with contextlib.suppress(Exception):
                self.on_alert(run)
        if self.on_steps is not None:
            with contextlib.suppress(Exception):
                self.on_steps(run)
        if self.on_kept is not None:
            self.on_kept()

    def _count(self, run: AutomationRun) -> None:
        """Count a run; a script an automation called is counted through
        that automation, not again on its own (rule AUTO-09)."""
        if run.kind == "script":
            self.scripts_today += 1
        else:
            self.runs_today += 1
        if run.called_by is not None:
            return
        if self.slowest_today is None or run.own_seconds > self.slowest_today.own_seconds:
            self.slowest_today = run
        if run.stalled:
            self.stalled_today += 1
            if len(self.stalled_runs) < STALLED_RUNS_KEPT_PER_DAY:
                self.stalled_runs.append(run)

    @property
    def last_stalled(self) -> AutomationRun | None:
        """Today's most recent run delayed or delaying."""
        return self.stalled_runs[-1] if self.stalled_runs else None

    def summary(self) -> dict[str, Any]:
        """For the diagnostics (rule AUTO-07)."""
        return {
            "watching": self.watching,
            "runs_today": self.runs_today,
            "script_runs_today": self.scripts_today,
            "delayed_or_delaying_today": self.stalled_today,
            "automations_with_a_normal": sum(
                1 for history in self._normals.values() if len(history) >= FEWEST_RUNS_FOR_NORMAL
            ),
            "timing": self.mode,
            "waiting_to_be_read": len(self._waiting),
            "runs_let_go": self.runs_let_go,
            "runs_the_clock_moved_under": self.runs_clock_moved,
            "runs_passed_over_by_the_budget": self.runs_passed_over,
            "slowest_today": None if self.slowest_today is None else self.slowest_today.as_dict(),
            "delayed_or_delaying_runs": {
                "listed": len(self.stalled_runs),
                "kept_at_most": STALLED_RUNS_KEPT_PER_DAY,
                "runs": [run.as_dict() for run in self.stalled_runs],
            },
        }


# --------------------------------------------------------- reading a trace


def _find_trace(traces: Any, waiting: _Waiting) -> Any:
    """The run's trace: by its run id, or, before Home Assistant 2026.11
    named it, by the context the run shares with its trace. Held from
    the run's start, it is found after Home Assistant has let it go."""
    if waiting.trace is not None:
        return waiting.trace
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


def measure(
    waiting: _Waiting, trace: Any, short: dict[str, Any], scripts: Iterable[AutomationRun] = (),
    clock: ClockReader | None = None, sources: Mapping[str, Any] | None = None,
    previous: Iterable[datetime] = (),
) -> AutomationRun | None:
    """Time one finished run in stages from its trace (rule AUTO-03),
    taking in the scripts it called and waited for (rule AUTO-09).
    `previous` is when the runs of a queued automation or script that
    started before this one finished (rule AUTO-12)."""
    started: datetime = short["timestamp"]["start"]
    finished: datetime | None = short["timestamp"]["finish"]
    if finished is None:
        return None
    elements = sorted(_elements(trace), key=lambda item: item[0])
    config = getattr(trace, "_config", None) or {}
    trigger_seconds = None
    trigger_at_most = False
    steps: list[tuple[datetime, str, Any]] = []
    for stamp, path, element in elements:
        if path.startswith("trigger"):
            source, at_most = _trigger_time(element, config, waiting.entity_id, clock)
            if source is not None and started >= source:
                trigger_seconds = (started - source).total_seconds()
                trigger_at_most = at_most
        elif path.startswith(("action/", "sequence/")):
            steps.append((stamp, path, element))
    actions_started = max(waiting.actions_started, started)
    conditions_seconds = (actions_started - started).total_seconds()
    actions_seconds = max((finished - actions_started).total_seconds(), 0.0)
    waits: list[tuple[datetime, datetime]] = []
    working: list[tuple[datetime, datetime, frozenset[str]]] = []
    working_steps: list[tuple[datetime, datetime, str]] = []
    busy: list[tuple[datetime, datetime]] = []
    timed: list[Step] = []
    in_line = _in_line(previous, actions_started, steps[0][0] if steps else finished)
    if in_line is not None:
        waits.append(in_line)
    context_id = waiting.context_id
    callees = [run for run in scripts if run.context_id == context_id and run.called_by is None]
    for index, ((stamp, path, element), (ended, at_most)) in enumerate(
        zip(steps, step_ends(steps, finished), strict=True)
    ):
        kind = step_kind(config, path)
        if kind == "condition" and at_most:
            # Nothing else runs while a condition is looked at, so it had
            # ended by the next step of any branch. A branch that stops at
            # its condition did not work until the others were done.
            ended, at_most = (steps[index + 1][0] if index + 1 < len(steps) else stamp), False
        if kind == TEMPLATED_ACTION:
            kind = _ran(element) or kind
        if kind == "wait":
            waits.append((stamp, _wait_end(element, stamp, ended)))
            continue
        if kind == "group":
            continue
        inside: Step | None = None
        script = _called_script(callees, kind, stamp, ended)
        if script is not None and script.finished is not None:
            callees.remove(script)
            script.called_by = waiting.entity_id
            ended, at_most, inside = script.finished, False, script.slowest
            waits.extend(script.waiting_only)
            working.extend(script.working)
            busy.extend(script.busy)
            # A step inside the script is named within it (rule AUTO-11).
            label = script.name or script.entity_id
            working_steps.extend((start, end, f"{label}: {name}") for start, end, name in script.working_steps)
        elif speaks(kind):
            # Speaking is waited for, not worked: left out of its own time.
            waits.append((stamp, ended))
        else:
            working.append((stamp, ended, _step_integrations(kind, element, sources or {})))
            working_steps.append((stamp, ended, f"{path} {kind}"))
            if not at_most:
                busy.append((stamp, ended))
        timed.append(Step(path, kind, max((ended - stamp).total_seconds(), 0.0), at_most, inside))
    slowest_steps = sorted(timed, key=cmp_to_key(_ranked))
    slowest_steps = slowest_steps[:SLOWEST_STEPS_KEPT]
    if in_line is not None:
        # Kept beside the slowest steps, since no step in the trace says it.
        queued = Step("", QUEUED, (in_line[1] - in_line[0]).total_seconds())
        slowest_steps = sorted((queued, *slowest_steps[: SLOWEST_STEPS_KEPT - 1]), key=cmp_to_key(_ranked))
    slowest = slowest_steps[0] if slowest_steps else None
    # Waiting on purpose is the time some branch waited and none was known
    # to work. A step known only to have ended by the end of its block is
    # not known to have worked until then.
    waiting_only = _less(waits, busy)
    waiting_seconds = min(sum((end - start).total_seconds() for start, end in waiting_only), actions_seconds)
    # A trigger to start known only as "at most" may be Home Assistant's
    # own spread of its timers, so it is kept out of the run's own time
    # (rule AUTO-10).
    own = (0.0 if trigger_at_most else trigger_seconds or 0.0) + conditions_seconds + actions_seconds - waiting_seconds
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
        kind=waiting.kind,
        context_id=context_id,
        finished=finished,
        slowest_steps=slowest_steps,
        working=working,
        waiting_only=waiting_only,
        busy=busy,
        trigger_at_most=trigger_at_most,
        trigger=waiting.source,
        working_steps=working_steps,
    )


def _clock_ahead() -> float:
    """Home Assistant's clock less the machine's own, which is never put
    right."""
    return dt_util.utcnow().timestamp() - time.monotonic()


def _clock_moved(waiting: _Waiting) -> bool:
    """Whether the clock was moved since the run was heard, by more than
    a clock being kept to time drifts (rule AUTO-13)."""
    allowed = CLOCK_MOVED_SECONDS + CLOCK_DRIFT_SHARE * (time.monotonic() - waiting.noted)
    return abs(_clock_ahead() - waiting.clock_ahead) > allowed


def _is_queued(trace: Any) -> bool:
    """Whether a run's automation or script runs one at a time, in line."""
    return bool((getattr(trace, "_config", None) or {}).get("mode") == "queued")


def _previous_finishes(
    traces: Any, waiting: _Waiting, trace: Any, short: dict[str, Any],
    noted: Iterable[tuple[datetime, datetime]] = (),
) -> list[datetime]:
    """When each run of a queued automation or script that started before
    this one finished, as `noted` and from the traces Home Assistant
    keeps; nothing for any other mode, whose runs never wait in line
    (rule AUTO-12)."""
    if not _is_queued(trace):
        return []
    bucket = traces.get(waiting.key)
    began, ended = short["timestamp"]["start"], short["timestamp"]["finish"]
    found = [finished for started, finished in noted if started <= began and (started, finished) != (began, ended)]
    for other in list(getattr(bucket, "runs", bucket).values()):
        if other is trace:
            continue
        when = other.as_short_dict().get("timestamp", {})
        started, finished = when.get("start"), when.get("finish")
        # A trace read back after a restart gives its times as text, and
        # finished before this run began.
        if isinstance(started, datetime) and isinstance(finished, datetime) and started <= began:
            found.append(finished)
    return found


def _in_line(
    previous: Iterable[datetime], actions_started: datetime, first_step: datetime
) -> tuple[datetime, datetime] | None:
    """The stretch a queued run waited for its previous run: from its own
    start to that run's finish, or to its own first step if that came
    first; None when it did not wait (rule AUTO-12)."""
    ended = min(max(previous, default=actions_started), first_step)
    if (ended - actions_started).total_seconds() < QUEUE_NAMED_SECONDS:
        return None
    return actions_started, ended


def _step_integrations(kind: str, element: Any, sources: Mapping[str, Any]) -> frozenset[str]:
    """The integrations a step worked in: its action's own, and the one
    behind each entity it acted on, such as Template for `switch.turn_on`
    on a template switch (rule AUTO-08)."""
    found = {kind.split(".", 1)[0]} if "." in kind else set()
    result = getattr(element, "_result", None) or {}
    params = result.get("params") if isinstance(result, dict) else None
    if isinstance(params, dict):
        for part in (params.get("target"), params.get("service_data")):
            named = part.get("entity_id") if isinstance(part, dict) else None
            for entity_id in [named] if isinstance(named, str) else named or ():
                source = sources.get(entity_id) if isinstance(entity_id, str) else None
                if isinstance(source, dict) and source.get("domain"):
                    found.add(source["domain"])
    return frozenset(found)


def _ran(element: Any) -> str | None:
    """The action a templated step ran, from what Home Assistant recorded
    of the call (rule AUTO-03)."""
    result = getattr(element, "_result", None) or {}
    params = result.get("params") if isinstance(result, dict) else None
    if isinstance(params, dict) and params.get("domain") and params.get("service"):
        return f"{params['domain']}.{params['service']}"
    return None


def _called_script(
    callees: list[AutomationRun], kind: str, stamp: datetime, ended: datetime
) -> AutomationRun | None:
    """The script a step called by name and waited for: run under the
    same context, started within the step (rule AUTO-09). `script.turn_on`
    does not wait, and is not tied."""
    for run in callees:
        if run.entity_id == kind and stamp <= run.started <= ended:
            return run
    return None


def _slower(step: Step, than: Step) -> bool:
    """The longer step is the slower, whether its end is known exactly or
    only to within its block; of two as long, the one known exactly
    (rule AUTO-04)."""
    if step.seconds != than.seconds:
        return step.seconds > than.seconds
    return than.at_most and not step.at_most


def _ranked(one: Step, other: Step) -> int:
    """The slower step first (rule AUTO-04)."""
    if _slower(one, other):
        return -1
    return 1 if _slower(other, one) else 0


def step_ends(steps: list[tuple[datetime, str, Any]], finished: datetime) -> list[tuple[datetime, bool]]:
    """When each step ended, from the steps in time order: at the start
    of the next step that is neither one of its own sub-steps nor in
    another branch of a `parallel` it is in, or else at the end of the
    run. Branches of `parallel` run side by side, so a step whose end is
    found only outside its block is known to end only by then: at most
    (rule AUTO-04)."""
    ends: list[tuple[datetime, bool]] = []
    for index, (stamp, path, _element) in enumerate(steps):
        blocks = _parallel_blocks(path)
        found: tuple[datetime, bool] = (finished, bool(blocks))
        for later_stamp, later_path, _later in steps[index + 1 :]:
            if later_stamp < stamp or later_path.startswith(path + "/"):
                continue
            if any(later_path.startswith(block) and not later_path.startswith(branch) for block, branch in blocks):
                continue
            found = (later_stamp, any(not later_path.startswith(block) for block, _branch in blocks))
            break
        ends.append(found)
    return ends


def _parallel_blocks(path: str) -> list[tuple[str, str]]:
    """Each `parallel` a step is in: the block's path, and the path of
    the step's own branch in it."""
    parts = path.split("/")
    return [
        ("/".join(parts[: at + 1]) + "/", "/".join(parts[: at + 2]) + "/")
        for at, part in enumerate(parts[:-1])
        if part == "parallel"
    ]


def _wait_end(element: Any, stamp: datetime, ended: datetime) -> datetime:
    """A delay's own end, from the length Home Assistant recorded for it,
    or else the end of its place in the run (rule AUTO-04)."""
    result = getattr(element, "_result", None) or {}
    delay = result.get("delay") if isinstance(result, dict) else None
    if isinstance(delay, (int, float)) and delay >= 0:
        return min(stamp + timedelta(seconds=delay), ended)
    return ended


def _less(spans: list[tuple[datetime, datetime]], less: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """The stretches covered by the spans and not by any of the others."""
    removed = _merged(less)
    left: list[tuple[datetime, datetime]] = []
    for start, end in _merged(spans):
        cursor = start
        for cut_start, cut_end in removed:
            if cut_end <= cursor or cut_start >= end:
                continue
            if cut_start > cursor:
                left.append((cursor, cut_start))
            cursor = max(cursor, cut_end)
            if cursor >= end:
                break
        if cursor < end:
            left.append((cursor, end))
    return left


def _merged(spans: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    merged: list[tuple[datetime, datetime]] = []
    for start, end in sorted(spans):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _elements(trace: Any) -> Iterable[tuple[datetime, str, Any]]:
    steps = getattr(trace, "_trace", None) or {}
    for elements in steps.values():
        for element in elements:
            stamp = getattr(element, "_timestamp", None)
            if stamp is None:
                stamp = element.as_dict()["timestamp"]
            yield stamp, element.path, element


def _trigger_time(
    element: Any, config: dict[str, Any], entity_id: str, clock: ClockReader | None
) -> tuple[datetime | None, bool]:
    """When the run was due to begin, and whether that is known only as
    "no earlier than" (rules AUTO-03, AUTO-10): when the state changed or
    the event was fired; for a trigger that waits on purpose, when its
    wait ended; for a time or a time pattern, the moment Home Assistant's
    own timer was set for. Sun, calendar and other triggers do not record
    when they were due, and have none."""
    variables = getattr(element, "_variables", None) or {}
    trigger = variables.get("trigger")
    if not isinstance(trigger, dict):
        return None, False
    platform = trigger.get("platform")
    now = trigger.get("now")
    if platform in ("time", "time_pattern") and isinstance(now, datetime):
        return _clock_trigger_time(platform, now, trigger, _trigger_config(config, trigger), entity_id, clock)
    to_state = trigger.get("to_state")
    waited = trigger.get("for")
    if isinstance(to_state, State):
        if isinstance(waited, timedelta):
            return to_state.last_updated + waited, False
        return (None, False) if waited else (to_state.last_updated, False)
    event = trigger.get("event")
    if isinstance(event, Event) and not waited:
        return event.time_fired, False
    return None, False


def _clock_trigger_time(
    platform: str, now: datetime, trigger: dict[str, Any], own: dict[str, Any], entity_id: str,
    clock: ClockReader | None,
) -> tuple[datetime | None, bool]:
    """A time or a time pattern's due moment. A time set from a helper
    holding a date, or from a timestamp sensor, is handed over exactly by
    Home Assistant; any other clock time is read from Home Assistant's own
    timer, or failing that is known to be no earlier than 0.05 s past the
    whole second it was set for (rule AUTO-10)."""
    helper = trigger.get("entity_id")
    if platform == "time" and isinstance(helper, str) and clock is not None and clock.date_and_time(helper):
        return now, False
    found = clock.timers(entity_id) if clock is not None else None
    if found:
        due = timer_due(found, now)
        if due is not None:
            return due, False
    if found is not None and clock is not None:
        return None, False
    second = _pattern_due(now, own) if platform == "time_pattern" else clock_due(now, own.get("at"))
    if second is None:
        return None, False
    return second + timedelta(seconds=EARLIEST_SECONDS), True


def _trigger_config(config: dict[str, Any], trigger: dict[str, Any]) -> dict[str, Any]:
    """The automation's own configuration of the trigger that fired, found
    by its place in the list."""
    triggers = config.get("triggers", config.get("trigger"))
    if isinstance(triggers, dict):
        triggers = [triggers]
    try:
        found = triggers[int(trigger.get("idx", ""))] if isinstance(triggers, list) else None
    except (ValueError, IndexError):
        return {}
    return found if isinstance(found, dict) else {}


# How far back a time pattern's due moment is looked for: a run that
# began more than this after it is not timed from it.
PATTERN_LOOK_BACK_SECONDS = 60


def _pattern_due(fired: datetime, pattern: dict[str, Any]) -> datetime | None:
    """The latest whole second, at or before the moment a time pattern
    fired, that the pattern matches, in Home Assistant's own time zone, as
    Home Assistant matches it (rule AUTO-10). Home Assistant hands the
    trigger the moment it ran, not the one it was due."""
    hours, minutes, seconds = (pattern.get(key) for key in ("hours", "minutes", "seconds"))
    if hours is None and minutes is None and seconds is None:
        return None
    if minutes is None and hours is not None:
        minutes = 0
    if seconds is None and minutes is not None:
        seconds = 0
    try:
        matches = (
            set(dt_util.parse_time_expression(hours, 0, 23)),
            set(dt_util.parse_time_expression(minutes, 0, 59)),
            set(dt_util.parse_time_expression(seconds, 0, 59)),
        )
    except (ValueError, TypeError):
        return None
    moment = dt_util.as_local(fired).replace(microsecond=0)
    for _ in range(PATTERN_LOOK_BACK_SECONDS + 1):
        if moment.hour in matches[0] and moment.minute in matches[1] and moment.second in matches[2]:
            return moment
        moment -= timedelta(seconds=1)
    return None


# What a step whose action is a template is called.
TEMPLATED_ACTION = "templated action"


def step_kind(config: dict[str, Any], path: str) -> str:
    """What a step in the trace was, read from the automation's own
    configuration: a wait on purpose, a command, a group of other steps,
    a condition it looked at, or another step. Home Assistant's trace
    counts the lists and sequences it puts around a step written without
    them, so those are allowed for (rule AUTO-04)."""
    if path.split("/")[-2:-1] in (["condition"], ["conditions"]):
        return "condition"
    node: Any = config.get("actions", config.get("action", config.get("sequence")))
    parts = path.split("/")
    for at, part in enumerate(parts[1:], 1):
        if isinstance(node, dict) and part.isdigit():
            # One step written without a list: Home Assistant makes the list.
            node = [node]
        if isinstance(node, list):
            if not part.isdigit() or int(part) >= len(node):
                return "step"
            node = node[int(part)]
        elif isinstance(node, dict):
            if part == "sequence" and part not in node and parts[at - 2] == "parallel":
                # A branch of `parallel` written as a step on its own: Home
                # Assistant puts it in a sequence.
                node = [node]
            else:
                node = node.get(part, node.get(f"{part}s"))
        else:
            return "step"
    if isinstance(node, list):
        return "group"
    if parts[-1] == "if":
        # An `if` written as a template.
        return "condition"
    if not isinstance(node, dict):
        return "step"
    if any(key in node for key in WAIT_STEPS):
        return "wait"
    service = node.get("action", node.get("service"))
    if isinstance(service, str):
        # An action named by a template is named by what it ran when the
        # trace says, and never by its template's text (rule AUTO-03).
        return TEMPLATED_ACTION if "{{" in service or "{%" in service else service
    if any(key in node for key in CONTAINER_STEPS):
        return "group"
    return "step"


# A stall that held a run less than this did not hold it up: too short
# for anyone to notice (rules AUTO-08, AUTO-11).
HELD_NAMED_SECONDS = 0.01


def held_during(stalls: Iterable[Stall], run: AutomationRun) -> list[dict[str, Any]]:
    """Each stall that fell in the run's own time, as rule AUTO-08
    judges it: whose it was, what it was working on, why, how long it
    held the run, the step running then, and whether the run's own step
    caused it (rule AUTO-11). Names only, never values. A hold under
    0.01 s is left out."""
    began = run.started - timedelta(seconds=run.trigger_seconds or 0.0)
    ended = run.started + timedelta(seconds=run.conditions_seconds + run.actions_seconds)
    found: list[dict[str, Any]] = []
    for stall in stalls:
        stall_began = stall.ended - timedelta(seconds=stall.seconds)
        start, end = max(stall_began, began), min(stall.ended, ended)
        if (end - start).total_seconds() < HELD_NAMED_SECONDS or any(
            a <= stall_began and stall.ended <= b for a, b in run.waiting_only
        ):
            continue
        name = stall.cause.integration or "unknown"
        mine, theirs = stalls_during([stall], run)
        if not mine and not theirs:
            continue
        step, most = "", 0.0
        for a, b, label in run.working_steps:
            overlap = (min(b, stall.ended) - max(a, stall_began)).total_seconds()
            if overlap > most:
                step, most = label, overlap
        found.append({
            "by": name,
            "working_on": stall.cause.working_on,
            "why": why_of(stall.cause.where, stall.cause.integration),
            "seconds": round((end - start).total_seconds(), 3),
            "step": step,
            "caused": bool(theirs),
        })
    return found


# The kinds of thing whose change a person makes or causes: a run one of
# these set off may have someone waiting on it (rule AUTO-11).
PERSON_DOMAINS = frozenset({
    "alarm_control_panel", "binary_sensor", "button", "cover", "device_tracker", "event", "fan", "input_boolean",
    "input_button", "input_select", "light", "lock", "media_player", "person", "remote", "scene", "select", "switch",
})


def someone_waiting(source: str) -> bool:
    """Whether a run set off this way may have someone waiting on it: a
    device or a person's change, an event, a tag, a phone, a voice; not a
    clock, the sun, a reading or Home Assistant starting (rule AUTO-11)."""
    if source.startswith("state of "):
        return source[len("state of "):].split(".", 1)[0] in PERSON_DOMAINS
    return source.startswith(("event '", "mqtt topic", "Tag scanned", "webhook", "device", "zone", "conversation",
                              "sentence", "litejet"))


def stalls_during(stalls: Iterable[Stall], run: AutomationRun) -> tuple[list[str], list[str]]:
    """The integrations whose stalls fell in the run's own time, not
    while it only waited on purpose: those that delayed it, by a hundredth
    of a second or more, and those the run caused, its own machinery or
    the integration of a step it was running then (rule AUTO-08)."""
    began = run.started - timedelta(seconds=run.trigger_seconds or 0.0)
    ended = run.started + timedelta(seconds=run.conditions_seconds + run.actions_seconds)
    delayed_by: list[str] = []
    delaying: list[str] = []
    for stall in stalls:
        stall_began = stall.ended - timedelta(seconds=stall.seconds)
        if stall_began > ended or stall.ended < began:
            continue
        if any(start <= stall_began and stall.ended <= end for start, end in run.waiting_only):
            continue
        name = stall.cause.integration or "unknown"
        # Automation or script code is the run's own only once the run has
        # begun; one that stalled while the run waited to start was another
        # run's. A stall is seen up to a look late, so its start may read
        # up to a look early.
        own_code = name in OWN_CODE and stall_began >= run.started - timedelta(seconds=stall.look_seconds)
        caused = own_code or any(
            name in domains and start <= stall.ended and end >= stall_began for start, end, domains in run.working
        )
        # A stall that only touched the run's edge did not hold it up.
        if not caused and (min(stall.ended, ended) - max(stall_began, began)).total_seconds() < HELD_NAMED_SECONDS:
            continue
        names = delaying if caused else delayed_by
        if name not in names:
            names.append(name)
    return delayed_by, delaying


def _touched_by_a_stall(stalls: Iterable[Stall], began: datetime, ended: datetime) -> bool:
    """Whether a stall overlapped this stretch (rule BUD-05)."""
    return any(
        stall.ended > began and stall.ended - timedelta(seconds=stall.seconds) < ended for stall in stalls
    )
