# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/commands.py, Version: 0.0.8 (2026-12-18)

"""Commands Home Assistant held (rule LOOP-16).

A command sent to a device, such as turning on a light, passes through
one place in Home Assistant on its way to the device's integration: the
entity's own request call. Latency Sentinel puts a stopwatch there while
monitoring is on and splits each command into three parts: the wait for
its turn, Home Assistant's own code running for it, and the wait for an
answer from outside Home Assistant. It changes nothing a command does,
and its own bookkeeping never raises.

A command is listed when Home Assistant held it for half a second or
more: its turn, its own code, and any stall that overlapped its wait.
Time alone never lists one: a slow device is Device Sentinel's to judge.

Every command to an entity is also kept for 14 days, with who sent it,
the action asked for, and Home Assistant's own part, so the Devices view
can list every device that got a command, whatever its integration
(rule LOOP-19). Only names are kept, never what the command carried.
"""

from __future__ import annotations

import contextlib
import functools
import json
import inspect
import time
from collections import deque
from collections.abc import Callable, Coroutine, Generator, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .cause import why_of
from .updates import domain_of_module

if TYPE_CHECKING:
    from .loop_watch import Stall

# Held this long or longer, a command is listed (rule LOOP-16).
HELD_SECONDS = 0.5
# A command is judged once it has ended this long, so a stall that ended
# with it has been recorded first, as an automation run is (rule AUTO-08).
SETTLED_SECONDS = 1.0
# At most this many lines a day, and this many commands waiting to be
# judged at once; past it the oldest is judged at once rather than lost
# (rule LOOP-19).
LINES_PER_DAY = 500
WAITING_AT_MOST = 2000
# Commands waiting for the next write are at most this many; past it the
# oldest are let go and counted (rule LOOP-19).
UNWRITTEN_AT_MOST = 10_000
# Only the stalls that ended this long before a command was sent or later
# are read for it, as for an answer (rule LOOP-17).
RECENT_SECONDS = 5.0
# The actions asked for lately, by the context that asked, so a command
# can be named by its action (rule LOOP-19). A context older than the
# newest this many is forgotten.
ACTIONS_KEPT = 500
# The one place every command to an entity passes, as Home Assistant names it.
PLACE = ("homeassistant.helpers.entity", "Entity", "async_request_call")
# The happening kept (rule LOOP-16).
HELD = "command_held"
KINDS = (HELD,)
# Who sent a command, when a person did.
PERSON = "person"
# A turn shorter than this is not named in words.
TURN_NAMED_MS = 50
# A run that started this soon after a command was sent can still have
# sent it, the two clocks being read a moment apart, when no run had
# started before it.
SENT_LEEWAY = 0.05
# A wait shorter than this is not named in words.
WAITING_NAMED_MS = 10
# Commands to these are left out: their runs are Home Assistant's own
# work, timed as runs (rule AUTO-02).
LEFT_OUT = frozenset({"automation", "script"})


class Stretches:
    """A command's own code, timed each time it runs on the event loop:
    from when Home Assistant resumes it to when it next waits. Whatever
    the code raises, or is told to raise, passes through unchanged. Who
    asked is read once the first stretch has run: Home Assistant gives the
    entity the call's context there, and clears it once the entity writes
    its state more than 5 s later (rule LOOP-16)."""

    __slots__ = ("_coro", "_entity", "context", "first", "running")

    def __init__(self, coro: Coroutine[Any, Any, Any], entity: Any = None) -> None:
        self._coro = coro
        self._entity = entity
        self.context: Any = None
        self.first: float | None = None
        self.running = 0.0

    def _read_context(self) -> None:
        if self._entity is not None:
            self.context = getattr(self._entity, "_context", None)
            self._entity = None

    def __await__(self) -> Generator[Any, Any, Any]:
        inner = self._coro.__await__()
        clock = time.perf_counter
        value: Any = None
        error: BaseException | None = None
        while True:
            began = clock()
            if self.first is None:
                self.first = time.monotonic()
            try:
                waited_on = inner.throw(error) if error is not None else inner.send(value)
            except StopIteration as done:
                self.running += clock() - began
                self._read_context()
                return done.value
            except BaseException:
                self.running += clock() - began
                self._read_context()
                raise
            self.running += clock() - began
            self._read_context()
            try:
                value = yield waited_on
                error = None
            except BaseException as raised:  # noqa: BLE001 - handed on to the command's own code
                error, value = raised, None


@dataclass(slots=True)
class CommandDay:
    """One integration's commands today (rule LOOP-16)."""

    commands: int = 0
    held: int = 0
    longest_seconds: float = 0.0


@dataclass(slots=True)
class Sent:
    """One command timed, kept briefly for Device Sentinel's measure of
    the device's answer (rule LOOP-17)."""

    entity_id: str
    context_id: str
    sent: datetime
    ended: datetime
    turn: float
    running: float
    who: Callable[[], str] = field(repr=False)


@dataclass(slots=True)
class KeptCommand:
    """One command to an entity, kept in the file for 14 days (rules
    LOOP-19, STOR-06). Times in milliseconds."""

    local_date: str
    sent_utc: str
    entity_id: str
    device_id: str
    integration: str
    service: str
    who: str
    total_ms: int
    turn_ms: int
    running_ms: int
    held_ms: int
    held_by: str
    failed: bool
    # The step of the run that sent it, once the run is read, and what
    # Device Sentinel said of the device when it was sent (rules LOOP-19,
    # LOOP-20).
    step: str = ""
    device_state: str = ""

    @property
    def home_ms(self) -> int:
        """Home Assistant's own part: its turn, its own code and the
        stall's hold (rule LOOP-16)."""
        return self.turn_ms + self.running_ms + self.held_ms


@dataclass(slots=True)
class _Ended:
    """A command waiting to be judged once a stall that ended with it has
    been recorded."""

    integration: str
    entity_id: str
    device_id: str
    context: Any
    ended: datetime
    turn: float
    running: float
    waiting: float
    update_running: bool
    failed: bool
    service: str = ""


class CommandWatch:
    """Times each command while installed, counts each integration's
    commands for the day, and tells a command Home Assistant held
    (rule LOOP-16). Everything runs on the event loop."""

    def __init__(
        self,
        hass: HomeAssistant,
        on_line: Callable[[str, str, str, datetime], None],
        stalls: Callable[[datetime], Iterable[Stall]],
        started_by: Callable[[str, datetime, float], str | None],
        updating: Callable[[Any], bool],
        source_of: Callable[[str, str], str] | None = None,
    ) -> None:
        self.hass = hass
        self.on_line = on_line
        self._stalls = stalls
        self._started_by = started_by
        self._source_of = source_of
        self._updating = updating
        self.installed = False
        self.unreadable: list[str] = []
        self._original: tuple[Any, str, Any, Any] | None = None
        self._ended: deque[_Ended] = deque()
        self._unsub_judge: CALLBACK_TYPE | None = None
        self.today: dict[str, CommandDay] = {}
        self.lines_today = 0
        # Told of every command timed, for Device Sentinel's measure of
        # the device's answer (rule LOOP-17).
        self.on_command: Callable[[Sent], None] | None = None
        # Every command, kept for the next write, and told as it is kept
        # so an open dashboard can light Refresh (rules LOOP-19, DASH-10).
        self.unwritten: list[KeptCommand] = []
        # The step spans of the runs read lately, for a command kept after
        # its run was read (rule LOOP-19).
        self._runs_read: deque[tuple[str, list[tuple[datetime, datetime, str]]]] = deque(maxlen=RUNS_REMEMBERED)
        # Commands an automation or script sent that were written before
        # their run was read, waiting for it, and the steps found for
        # them since, for the next write to fill in (rule LOOP-19).
        self.awaiting: list[KeptCommand] = []
        self.step_updates: list[tuple[str, str, str, str]] = []
        # Temporary, until commands with no step are understood: the
        # commands already written out, and how many files each day.
        self._missing_told: set[tuple[str, str]] = set()
        self._missing_files: dict[str, int] = {}
        self.let_go = 0
        self.on_kept: Callable[[], None] | None = None
        # What Device Sentinel says of a device now (rule LOOP-20).
        self.state_of: Callable[[str], str] | None = None
        # The action each context asked for lately, by entity domain.
        self._actions: dict[str, dict[str, str]] = {}
        self._unsub_actions: CALLBACK_TYPE | None = None

    # ------------------------------------------------------- the stopwatch

    def install(self) -> None:
        """Put the stopwatch in place; a place that is not as expected is
        left alone and named in `unreadable`, to be said once in the log."""
        self.unreadable = []
        if self._original is not None:
            return
        module_name, class_name, name = PLACE
        try:
            owner = getattr(__import__(module_name, fromlist=[class_name]), class_name)
            original = owner.__dict__[name]
        except (ImportError, AttributeError, KeyError):
            original = None
        if original is None or not inspect.iscoroutinefunction(original):
            self.unreadable.append(f"{class_name}.{name}")
            return
        ours = functools.wraps(original)(self._timed(original))
        setattr(owner, name, ours)
        self._original = (owner, name, original, ours)
        self.installed = True
        # The action each command was asked for, read from Home Assistant's
        # own announcement of each call: its name only (rule LOOP-19).
        if self._unsub_actions is None:
            self._unsub_actions = self.hass.bus.async_listen(EVENT_CALL_SERVICE, self._note_action)

    def uninstall(self) -> None:
        """Take the stopwatch away: the place is given back as it was,
        unless something else has replaced it since. Commands waiting to be
        judged are let go."""
        if self._original is not None:
            owner, name, original, ours = self._original
            if owner.__dict__.get(name) is ours:
                setattr(owner, name, original)
            self._original = None
        self.installed = False
        if self._unsub_actions is not None:
            self._unsub_actions()
            self._unsub_actions = None
        self._actions.clear()
        if self._unsub_judge is not None:
            self._unsub_judge()
            self._unsub_judge = None
        self._ended.clear()

    def _timed(self, original: Any) -> Any:
        watch = self

        async def timed(entity: Any, coro: Any) -> Any:
            sent = time.monotonic()
            stretches = Stretches(coro, entity)
            failed = False
            try:
                update_running = watch._updating(entity)
            except Exception:  # noqa: BLE001 - never in a command's way
                update_running = False
            try:
                return await original(entity, stretches)
            except Exception:
                failed = True
                raise
            finally:
                with contextlib.suppress(Exception):
                    watch._command_ended(entity, sent, stretches, update_running, failed)

        return timed

    # ------------------------------------------------- each command, read

    def _command_ended(self, entity: Any, sent: float, stretches: Stretches, update_running: bool, failed: bool) -> None:
        """Count the command; each waits to be judged and kept once a stall
        that ended with it has been recorded."""
        total = time.monotonic() - sent
        platform = getattr(entity, "platform", None)
        integration = (
            getattr(platform, "platform_name", None) or domain_of_module(type(entity).__module__) or "unknown"
        )
        if integration in LEFT_OUT:
            return
        day = self.today.get(integration)
        if day is None:
            day = self.today[integration] = CommandDay()
        day.commands += 1
        if total > day.longest_seconds:
            day.longest_seconds = total
        if stretches.first is None:
            return
        turn = max(0.0, stretches.first - sent)
        context = stretches.context
        entity_id = entity.entity_id or ""
        ended_at = dt_util.utcnow()
        if self.on_command is not None and context is not None:
            sent_at = ended_at - timedelta(seconds=total)
            self.on_command(
                Sent(
                    entity_id, context.id, sent_at, ended_at, turn, stretches.running,
                    functools.partial(self._who, context, sent_at),
                )
            )
        running = stretches.running
        device = getattr(entity, "device_entry", None)
        if len(self._ended) >= WAITING_AT_MOST:
            self._judge_now(self._ended.popleft())
        self._ended.append(
            _Ended(
                integration, entity_id, getattr(device, "id", None) or "",
                context, ended_at, turn, running,
                max(0.0, total - turn - running), update_running, failed,
                self._action_of(context, entity_id),
            )
        )
        if self._unsub_judge is None:
            self._unsub_judge = async_call_later(self.hass, SETTLED_SECONDS, self._judge_ended)

    @callback
    def _note_action(self, event: Event) -> None:
        """Keep the name of the action a context asked for, by domain; the
        call's data is never read."""
        with contextlib.suppress(Exception):
            domain, service = event.data.get("domain"), event.data.get("service")
            if isinstance(domain, str) and isinstance(service, str):
                key = event.context.id
                actions = self._actions.pop(key, None) or {}
                actions[domain] = f"{domain}.{service}"
                self._actions[key] = actions
                if len(self._actions) > ACTIONS_KEPT:
                    del self._actions[next(iter(self._actions))]

    def _action_of(self, context: Any, entity_id: str) -> str:
        """The action asked for the entity: the one its own domain was
        asked for in the same context, as Home Assistant passes
        `homeassistant.turn_off` on as `switch.turn_off`."""
        actions = self._actions.get(getattr(context, "id", None) or "")
        if not actions:
            return ""
        return actions.get(entity_id.split(".", 1)[0], "")

    @callback
    def _judge_ended(self, _now: datetime | None = None) -> None:
        """Judge each command that has settled; come back for the rest."""
        self._unsub_judge = None
        settled_before = dt_util.utcnow() - timedelta(seconds=SETTLED_SECONDS)
        settled: list[_Ended] = []
        while self._ended and self._ended[0].ended <= settled_before:
            settled.append(self._ended.popleft())
        if settled:
            earliest = settled[0].ended - timedelta(
                seconds=settled[0].turn + settled[0].running + settled[0].waiting + RECENT_SECONDS
            )
            stalls = list(self._stalls(earliest))
            for command in settled:
                with contextlib.suppress(Exception):
                    self._judge(command, stalls)
            if self.on_kept is not None:
                self.on_kept()
        if self._ended:
            # Back as the next one settles.
            due = (self._ended[0].ended - settled_before).total_seconds()
            self._unsub_judge = async_call_later(self.hass, max(due, 0.05), self._judge_ended)

    def _judge_now(self, command: _Ended) -> None:
        """Judge a command before its second is up, when too many wait: a
        stall that ends with it may then go uncounted, but the command is
        kept (rule LOOP-19)."""
        began = command.ended - timedelta(
            seconds=command.turn + command.running + command.waiting + RECENT_SECONDS
        )
        with contextlib.suppress(Exception):
            self._judge(command, list(self._stalls(began)))
        if self.on_kept is not None:
            self.on_kept()

    def _judge(self, command: _Ended, stalls: list[Stall]) -> None:
        """Held: its turn, its own code, and the most a stall that
        overlapped its wait can have held it, less its own running time,
        which is its own (rule LOOP-16). Every command is kept (rule
        LOOP-19); one held half a second or more is also told."""
        total = command.turn + command.running + command.waiting
        holder, overlap = stall_overlapping(
            stalls, command.ended - timedelta(seconds=command.running + command.waiting), command.ended
        )
        held_by = (holder.cause.integration or "unknown") if holder is not None else ""
        held_by_stall = min(command.waiting, max(0.0, overlap - command.running))
        sent = command.ended - timedelta(seconds=total)
        who = self._who(command.context, sent)
        self._keep(
            KeptCommand(
                dt_util.as_local(sent).date().isoformat(), sent.isoformat(), command.entity_id,
                command.device_id, command.integration,
                # Read again here when the call's announcement came after a
                # command that ended at once.
                command.service or self._action_of(command.context, command.entity_id), who,
                round(total * 1000), round(command.turn * 1000), round(command.running * 1000),
                round(held_by_stall * 1000), held_by if held_by_stall > 0 else "", command.failed,
                "", self._state(command.device_id),
            )
        )
        if command.turn + command.running + held_by_stall < HELD_SECONDS:
            return
        day = self.today.get(command.integration)
        if day is not None:
            day.held += 1
        if self.lines_today >= LINES_PER_DAY:
            return
        self.lines_today += 1
        # What set off the run that sent it, so the line can say whether
        # someone was waiting (rule AUTO-11).
        source = (
            self._source_of(command.context.id, who)
            if self._source_of is not None and command.context is not None and who and who != PERSON else ""
        )
        named = holder is not None and held_by_stall > 0
        detail = "|".join(
            (
                command.entity_id, command.device_id, who,
                *(str(round(seconds * 1000)) for seconds in (total, command.turn, command.running, held_by_stall)),
                held_by if held_by_stall > 0 else "", str(round(command.waiting * 1000)),
                "1" if command.update_running else "0", "1" if command.failed else "0",
                # What the stall was working on and why (rules CAUSE-09,
                # CAUSE-10), and what set off the run that sent it.
                (holder.cause.working_on or "") if named and holder is not None else "",
                (why_of(holder.cause.where, holder.cause.integration) or "") if named and holder is not None else "",
                source.replace("|", "/"),
            )
        )
        self.on_line(HELD, command.integration, detail, command.ended)

    def _state(self, device_id: str) -> str:
        if self.state_of is None or not device_id:
            return ""
        try:
            return self.state_of(device_id)
        except Exception:  # noqa: BLE001 - a fault here must not lose the command
            return ""

    def name_steps(self, run: Any) -> None:
        """A run has been read: each command it sent that is still waiting
        to be written is given the step that sent it, the one running
        when it was sent (rule LOOP-19)."""
        steps = getattr(run, "working_steps", None) or []
        who = getattr(run, "entity_id", "")
        if not steps or not who:
            return
        self._runs_read.append((who, list(steps)))
        # Commands are kept as each finishes, not as each is sent, so a
        # slow one sent before this run can sit after its commands: every
        # waiting command is looked at.
        for command in self.unwritten:
            if command.who != who or command.step or not _inside(steps, datetime.fromisoformat(command.sent_utc)):
                continue
            command.step = _step_that_sent(steps, datetime.fromisoformat(command.sent_utc), command.service)
        # Already written before this run was read: the step is filled in
        # at the next write.
        for command in list(self.awaiting):
            sent = datetime.fromisoformat(command.sent_utc)
            if command.who != who or not _inside(steps, sent):
                continue
            step = _step_that_sent(steps, sent, command.service)
            if step:
                command.step = step
                self.step_updates.append((step, command.local_date, command.sent_utc, command.entity_id))
                self.awaiting.remove(command)

    def _keep(self, command: KeptCommand) -> None:
        """Keep a command for the next write; the oldest let go past the
        most kept. A command whose run was read before it was kept is given
        its step here."""
        if not command.step and command.who.startswith(("automation.", "script.")):
            sent = datetime.fromisoformat(command.sent_utc)
            for who, steps in reversed(self._runs_read):
                if who == command.who:
                    command.step = _step_that_sent(steps, sent, command.service)
                    if command.step:
                        break
        self.unwritten.append(command)
        if len(self.unwritten) > UNWRITTEN_AT_MOST:
            del self.unwritten[0]
            self.let_go += 1

    def _tell_missing_step(self, command: KeptCommand, steps: list[tuple[datetime, datetime, str]] | None) -> None:
        """Temporary (rule LOOP-19): a command a run sent that went into
        the file with no step is written to Latency Sentinel's folder with
        the run's steps and their times, or none when no run was read in
        time, names and times only, at most MISSING_STEP_FILES_A_DAY a
        day, so the cause can be found."""
        day = dt_util.now().date().isoformat()
        if day not in self._missing_files:
            self._missing_files = {day: 0}
            self._missing_told = set()
        key = (command.sent_utc, command.entity_id)
        if key in self._missing_told:
            return
        self._missing_told.add(key)
        written = self._missing_files[day]
        if written >= MISSING_STEP_FILES_A_DAY:
            return
        self._missing_files[day] = written + 1
        record = {
            "latency_sentinel": "a command given no step (temporary, rule LOOP-19)",
            "command": {"sent_utc": command.sent_utc, "entity_id": command.entity_id, "service": command.service,
                        "sent_by": command.who, "total_ms": command.total_ms},
            "run_read": steps is not None,
            "steps": [
                {"started_utc": start.isoformat(), "ended_utc": end.isoformat(), "step": label}
                for start, end, label in steps or []
            ],
        }
        stamp = dt_util.now().strftime("%Y-%m-%d_%H-%M-%S")
        path = Path(self.hass.config.path(MISSING_STEP_FOLDER, f"missing_step_{stamp}_{written + 1:02d}.json"))
        self.hass.async_add_executor_job(_write_text, path, json.dumps(record, indent=2))

    def written(self, commands: int, step_updates: int = 0) -> None:
        """The first `commands` commands and `step_updates` steps filled in
        are in the file. A command a run sent that went in with no step
        waits for its run (rule LOOP-19). It is told as missing once its
        run was read and still named no step, or once it has waited
        STEP_WAIT_AT_MOST, or when more than AWAITING_AT_MOST wait."""
        for command in self.unwritten[:commands]:
            if not command.step and command.who.startswith(("automation.", "script.")):
                self.awaiting.append(command)
        del self.unwritten[:commands]
        del self.step_updates[:step_updates]
        now = dt_util.utcnow()
        for command in list(self.awaiting):
            sent = datetime.fromisoformat(command.sent_utc)
            steps = next((steps for who, steps in reversed(self._runs_read)
                          if who == command.who and _inside(steps, sent)), None)
            if steps is not None or now - sent > STEP_WAIT_AT_MOST:
                self.awaiting.remove(command)
                self._tell_missing_step(command, steps)
        while len(self.awaiting) > AWAITING_AT_MOST:
            self._tell_missing_step(self.awaiting.pop(0), None)

    def _who(self, context: Any, sent: datetime) -> str:
        """The automation or script whose run sent it, a person, or
        unknown. Only a run that had started when the command was sent
        can have sent it."""
        if context is None:
            return ""
        started = self._started_by(context.id, sent, SENT_LEEWAY)
        if started:
            return started
        return PERSON if context.user_id else ""

    # ------------------------------------------------------------ the day

    def new_day(self) -> None:
        """At midnight: today's counts start again."""
        self.today = {}
        self.lines_today = 0

    def restore(self, days: dict[str, CommandDay]) -> None:
        """Today's counts read back from the commands kept, after a restart
        (rule STOR-08), added to any counted since."""
        for integration, kept in days.items():
            day = self.today.get(integration)
            if day is None:
                self.today[integration] = kept
                continue
            day.commands += kept.commands
            day.held += kept.held
            day.longest_seconds = max(day.longest_seconds, kept.longest_seconds)

    def as_dicts(self) -> dict[str, dict[str, Any]]:
        """Today's counts for the diagnostics download, longest first."""
        days = sorted(self.today.items(), key=lambda item: -item[1].longest_seconds)
        return {
            integration: {
                "commands": day.commands,
                "held": day.held,
                "longest_seconds": round(day.longest_seconds, 3),
            }
            for integration, day in days
        }


def stall_overlap(stalls: Iterable[Stall], began: datetime, ended: datetime) -> tuple[str, float]:
    """How long stalls overlapped this stretch, in seconds, a moment
    covered by two of them counted once, and the integration of the one
    that overlapped it most."""
    stall, total = stall_overlapping(stalls, began, ended)
    return ((stall.cause.integration or "unknown") if stall is not None else ""), total


def stall_overlapping(stalls: Iterable[Stall], began: datetime, ended: datetime) -> tuple[Stall | None, float]:
    """As stall_overlap, with the stall that overlapped most itself."""
    spans: list[tuple[datetime, datetime]] = []
    most = 0.0
    named: Stall | None = None
    for stall in stalls:
        start = max(stall.ended - timedelta(seconds=stall.seconds), began)
        end = min(stall.ended, ended)
        seconds = (end - start).total_seconds()
        if seconds <= 0:
            continue
        spans.append((start, end))
        if seconds > most:
            most = seconds
            named = stall
    total = 0.0
    reached: datetime | None = None
    for start, end in sorted(spans):
        if reached is not None and start < reached:
            start = reached
        if end > start:
            total += (end - start).total_seconds()
        reached = end if reached is None else max(reached, end)
    return named, total


STEP_LEEWAY = timedelta(milliseconds=5)
# How long a command written with no step waits for its run to be read,
# and how many wait at once (rule LOOP-19).
STEP_WAIT_AT_MOST = timedelta(minutes=30)
AWAITING_AT_MOST = 500
RUNS_REMEMBERED = 200
# Temporary, until commands with no step are understood (rule LOOP-19).
MISSING_STEP_FOLDER = "latency_sentinel"
MISSING_STEP_FILES_A_DAY = 20


def _step_that_sent(steps: list[tuple[datetime, datetime, str]], sent: datetime, service: str) -> str:
    """The step that sent a command (rule LOOP-19). Home Assistant
    announces a command a moment before its trace stamps the step, and
    each step runs to the next one's start, so the step before can also
    hold the moment. The step whose action is the command's wins; failing
    that, the latest to start."""
    held = [(start, label) for start, end, label in steps
            if start <= sent + STEP_LEEWAY and sent - STEP_LEEWAY <= end]
    if not held:
        return ""
    wanted = service.partition(".")[2]
    for start, label in sorted(held, reverse=True):
        kind = label.rsplit(" ", 1)[-1]
        if kind == service or (wanted and kind.partition(".")[2] == wanted):
            return label
    return max(held)[1]


def _inside(steps: list[tuple[datetime, datetime, str]], sent: datetime) -> bool:
    """Whether a moment falls within a run, a second either side."""
    return (min(start for start, _end, _label in steps) - timedelta(seconds=1) <= sent
            <= max(end for _start, end, _label in steps) + timedelta(seconds=1))


def _write_text(path: Path, text: str) -> None:
    """Write a file in Latency Sentinel's folder, on a worker thread, whole
    or not at all."""
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        part.write_text(text, encoding="utf-8")
        part.replace(path)

