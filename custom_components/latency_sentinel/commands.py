# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/commands.py, Version: 0.0.7 (2026-12-14)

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
"""

from __future__ import annotations

import contextlib
import functools
import inspect
import time
from collections import deque
from collections.abc import Callable, Coroutine, Generator, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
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
# judged at once.
LINES_PER_DAY = 500
WAITING_AT_MOST = 200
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
class _Ended:
    """A command of half a second or more, waiting to be judged."""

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


class CommandWatch:
    """Times each command while installed, counts each integration's
    commands for the day, and tells a command Home Assistant held
    (rule LOOP-16). Everything runs on the event loop."""

    def __init__(
        self,
        hass: HomeAssistant,
        on_line: Callable[[str, str, str, datetime], None],
        stalls: Callable[[], Iterable[Stall]],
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
        self._ended: deque[_Ended] = deque(maxlen=WAITING_AT_MOST)
        self._unsub_judge: CALLBACK_TYPE | None = None
        self.today: dict[str, CommandDay] = {}
        self.lines_today = 0
        # Told of every command timed, for Device Sentinel's measure of
        # the device's answer (rule LOOP-17).
        self.on_command: Callable[[Sent], None] | None = None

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
        """Count the command; one of half a second or more waits to be
        judged once a stall that ended with it has been recorded."""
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
        if self.on_command is not None and context is not None:
            ended_at = dt_util.utcnow()
            sent_at = ended_at - timedelta(seconds=total)
            self.on_command(
                Sent(
                    entity.entity_id or "", context.id, sent_at, ended_at, turn, stretches.running,
                    functools.partial(self._who, context, sent_at),
                )
            )
        if total < HELD_SECONDS:
            return
        running = stretches.running
        device = getattr(entity, "device_entry", None)
        self._ended.append(
            _Ended(
                integration, entity.entity_id or "", getattr(device, "id", None) or "",
                stretches.context, dt_util.utcnow(), turn, running,
                max(0.0, total - turn - running), update_running, failed,
            )
        )
        if self._unsub_judge is None:
            self._unsub_judge = async_call_later(self.hass, SETTLED_SECONDS, self._judge_ended)

    @callback
    def _judge_ended(self, _now: datetime | None = None) -> None:
        """Judge each command that has settled; come back for the rest."""
        self._unsub_judge = None
        settled_before = dt_util.utcnow() - timedelta(seconds=SETTLED_SECONDS)
        stalls = list(self._stalls())
        while self._ended and self._ended[0].ended <= settled_before:
            with contextlib.suppress(Exception):
                self._judge(self._ended.popleft(), stalls)
        if self._ended:
            # Back as the next one settles.
            due = (self._ended[0].ended - settled_before).total_seconds()
            self._unsub_judge = async_call_later(self.hass, max(due, 0.05), self._judge_ended)

    def _judge(self, command: _Ended, stalls: list[Stall]) -> None:
        """Held: its turn, its own code, and the most a stall that
        overlapped its wait can have held it, less its own running time,
        which is its own (rule LOOP-16)."""
        total = command.turn + command.running + command.waiting
        holder, overlap = stall_overlapping(
            stalls, command.ended - timedelta(seconds=command.running + command.waiting), command.ended
        )
        held_by = (holder.cause.integration or "unknown") if holder is not None else ""
        held_by_stall = min(command.waiting, max(0.0, overlap - command.running))
        if command.turn + command.running + held_by_stall < HELD_SECONDS:
            return
        day = self.today.get(command.integration)
        if day is not None:
            day.held += 1
        if self.lines_today >= LINES_PER_DAY:
            return
        self.lines_today += 1
        who = self._who(command.context, command.ended - timedelta(seconds=total))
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
