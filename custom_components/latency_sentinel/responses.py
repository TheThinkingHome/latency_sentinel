# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/responses.py, Version: 1.5.2 (2026-12-30)

"""Device Sentinel's measure of a device's answer (rule LOOP-17).

Device Sentinel times how long a device takes to carry out a command and
fires `device_sentinel_response` once it knows the outcome, one event per
entity. Latency Sentinel keeps a short note of every command it times,
pairs each event with its command, takes Home Assistant's own part out,
and tells what is left: the time at the device and the network. Neither
integration imports or reads the other; either works alone. Nothing here
runs unless Device Sentinel sends the event, and its bookkeeping never
raises.
"""

from __future__ import annotations

import contextlib
import statistics
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .commands import Sent, stall_overlap

if TYPE_CHECKING:
    from .loop_watch import Stall

# The event Device Sentinel fires (agreed with Device Sentinel, rule LOOP-17).
EVENT_RESPONSE = "device_sentinel_response"
# Each command is kept this long for its event: Device Sentinel's longest
# wait, 5 minutes for a battery device, and half a minute more.
KEPT_SECONDS = 330.0
# At most this many commands kept at once; past it the oldest go and are
# counted, so a flood of commands cannot grow the memory.
KEPT_AT_MOST = 2000
# An event's send time and Latency Sentinel's may differ by this much and
# still be the same command: both are read as Home Assistant hands it on.
SAME_SEND_SECONDS = 2.0
# A device's part this long or longer is told as a line, as is any
# command the device did not answer or refused (rule LOOP-17).
TOLD_SECONDS = 1.0
LINES_PER_DAY = 500
# Answers waiting for the next write are at most this many; past it the
# oldest are let go and counted, so a file that cannot be written does
# not fill memory.
UNWRITTEN_AT_MOST = 10_000
# A stall's hold on an answer is counted by length: under the first,
# up to the second, and the second or more.
HOLD_LENGTHS = (0.5, 1.0)
# The happening kept, and the outcomes Device Sentinel sends.
RESPONSE = "device_response"
KINDS = (RESPONSE,)
CONFIRMED = "confirmed"
NO_RESPONSE = "no_response"
FAILED = "failed"
SUPERSEDED = "superseded"
# Home Assistant keeps a command's context on an entity this long; an
# answer later than this cannot carry it, so it may have been someone at
# the switch rather than the device answering (agreed with Device
# Sentinel, rule LOOP-17).
CONTEXT_SECONDS = 5.0
# Each integration's device times kept for the day's typical figure.
TIMES_KEPT = 2000
# An answer is read this long after it is heard, as a command is: an answer
# that waited behind a stall is heard the moment the stall ends, before the
# stall itself has been recorded.
SETTLED_SECONDS = 1.0
# Only the stalls that ended this long before the command was sent or
# later are read for it: none earlier can have touched it, and a day can
# hold 5,000.
RECENT_SECONDS = 5.0


@dataclass(slots=True)
class ResponseDay:
    """One integration's answers on one day, as Device Sentinel told
    them, kept in the file for a year (rule STOR-06)."""

    local_date: str = ""
    integration: str = ""
    events: int = 0
    paired: int = 0
    confirmed: int = 0
    no_response: int = 0
    failed: int = 0
    superseded: int = 0
    touched_by_stall: int = 0
    touched_under_half_second: int = 0
    touched_half_to_one_second: int = 0
    touched_one_second_or_more: int = 0
    told: int = 0
    device_ms: list[int] = field(default_factory=list)

    def add(self, other: ResponseDay) -> None:
        """Another record of the same day added in, as after a restart."""
        for name in (
            "events", "paired", "confirmed", "no_response", "failed", "superseded", "touched_by_stall",
            "touched_under_half_second", "touched_half_to_one_second", "touched_one_second_or_more", "told",
        ):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        self.device_ms = [*other.device_ms, *self.device_ms][-TIMES_KEPT:]


@dataclass(slots=True)
class Answer:
    """One answer from Device Sentinel paired with its command, kept in
    the file for 14 days (rules LOOP-17, STOR-06). Times in
    milliseconds; None where it cannot be known."""

    local_date: str
    sent_utc: str
    entity_id: str
    device_id: str
    integration: str
    service: str
    outcome: str
    who: str
    home_ms: int
    device_ms: int | None
    usual_ms: int | None
    waited_ms: int | None
    held_ms: int | None
    held_by: str
    from_set_message: bool
    upstream_down: str
    late: bool
    told: bool
    # Where a stall held it: inside Home Assistant's part, and while the
    # answer waited to be read. Not known for answers kept before.
    home_held_ms: int | None = None
    answer_held_ms: int | None = None


class ResponseWatch:
    """Keeps each command briefly, hears Device Sentinel's event, and
    tells the device's part of a command (rule LOOP-17). Everything runs
    on the event loop."""

    def __init__(
        self,
        hass: HomeAssistant,
        on_line: Callable[[str, str, str, datetime], None],
        stalls: Callable[[datetime], Iterable[Stall]],
    ) -> None:
        self.hass = hass
        self.on_line = on_line
        self._stalls = stalls
        self._kept: deque[Sent] = deque()
        self._heard_list: deque[tuple[datetime, Mapping[str, Any]]] = deque()
        self._unsub: CALLBACK_TYPE | None = None
        self._unsub_settled: CALLBACK_TYPE | None = None
        self.today: dict[str, ResponseDay] = {}
        self.today_date = dt_util.now().date().isoformat()
        # Yesterday's counts until they are written.
        self.finished: list[ResponseDay] = []
        self.unwritten: list[Answer] = []
        self.let_go = 0
        self.unpaired = 0
        self.dropped = 0
        self.unreadable = 0
        self.lines_today = 0
        # Told as each answer is kept, so an open dashboard can light
        # Refresh (rule DASH-10).
        self.on_kept: Callable[[], None] | None = None
        # Each answer kept, for the alerts (rule NOTE-05).
        self.on_alert: Callable[[Answer], None] | None = None
        # Each device that confirmed a command, and when it reported: it
        # has not stopped reporting (rule LOOP-20).
        self.on_confirmed: Callable[[str, datetime], None] | None = None

    # ------------------------------------------------------------ listening

    @callback
    def start(self) -> None:
        """Listen for Device Sentinel's event while monitoring is on."""
        if self._unsub is None:
            self._unsub = self.hass.bus.async_listen(EVENT_RESPONSE, self._heard)

    @callback
    def stop(self) -> None:
        """Stop listening, read the answers already heard, and let the
        kept commands go."""
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        if self._unsub_settled is not None:
            self._unsub_settled()
            self._unsub_settled = None
        while self._heard_list:
            _, data = self._heard_list.popleft()
            with contextlib.suppress(Exception):
                self._read(data)
        self._kept.clear()

    @property
    def kept(self) -> int:
        """How many commands are kept for an event now."""
        return len(self._kept)

    @property
    def listening(self) -> bool:
        """Whether Device Sentinel's event is heard."""
        return self._unsub is not None

    def new_day(self) -> None:
        """At midnight: yesterday's counts wait to be written and today's
        start again."""
        today = dt_util.now().date().isoformat()
        if today == self.today_date:
            return
        self.finished.extend(self.today.values())
        self.today = {}
        self.today_date = today
        self.unpaired = self.dropped = self.unreadable = self.lines_today = 0

    def restore(self, days: list[ResponseDay]) -> None:
        """Today's counts read back after a restart (rule STOR-08)."""
        for kept in days:
            if kept.local_date != self.today_date:
                continue
            day = self.today.get(kept.integration)
            if day is None:
                self.today[kept.integration] = kept
            else:
                day.add(kept)

    def snapshot(self) -> list[ResponseDay]:
        """Every day's counts still to be written: yesterday's, if not yet
        written, and today's so far."""
        return [*self.finished, *self.today.values()]

    def written(self, finished: int, answers: int) -> None:
        """The first `finished` of yesterday's counts and the first
        `answers` answers are in the file."""
        del self.finished[:finished]
        del self.unwritten[:answers]

    # ------------------------------------------------------- each command

    def note(self, command: Sent) -> None:
        """Keep a command until its event can no longer come."""
        if self._unsub is None:
            return
        kept = self._kept
        kept.append(command)
        cutoff = command.ended - timedelta(seconds=KEPT_SECONDS)
        while kept and kept[0].ended < cutoff:
            kept.popleft()
        while len(kept) > KEPT_AT_MOST:
            kept.popleft()
            self.dropped += 1

    def _find(self, context_id: str, entity_id: str, sent: datetime) -> Sent | None:
        """The command this event is about: its context and entity, the
        one sent nearest the event's time."""
        found: Sent | None = None
        nearest = SAME_SEND_SECONDS
        for command in self._kept:
            if command.context_id != context_id or command.entity_id != entity_id:
                continue
            apart = abs((command.sent - sent).total_seconds())
            if apart <= nearest:
                found, nearest = command, apart
        return found

    # ---------------------------------------------------------- each event

    @callback
    def _heard(self, event: Event) -> None:
        with contextlib.suppress(Exception):
            self._heard_list.append((dt_util.utcnow(), dict(event.data)))
            if self._unsub_settled is None:
                self._unsub_settled = async_call_later(self.hass, SETTLED_SECONDS, self._read_settled)

    @callback
    def _read_settled(self, _now: datetime | None = None) -> None:
        """Read each answer heard long enough ago; come back for the rest."""
        self._unsub_settled = None
        settled_before = dt_util.utcnow() - timedelta(seconds=SETTLED_SECONDS)
        heard = self._heard_list
        while heard and heard[0][0] <= settled_before:
            _, data = heard.popleft()
            with contextlib.suppress(Exception):
                self._read(data)
        if heard:
            self._unsub_settled = async_call_later(self.hass, SETTLED_SECONDS, self._read_settled)

    def _read(self, data: Mapping[str, Any]) -> None:
        sent = _time(data.get("sent"))
        entity_id = data.get("entity_id")
        context_id = data.get("context_id")
        outcome = data.get("outcome")
        if sent is None or not isinstance(entity_id, str) or not isinstance(context_id, str) or not isinstance(outcome, str):
            self.unreadable += 1
            return
        integration = str(data.get("integration") or "unknown")
        day = self.today.get(integration)
        if day is None:
            day = self.today[integration] = ResponseDay(self.today_date, integration)
        day.events += 1
        if outcome == CONFIRMED:
            day.confirmed += 1
        elif outcome == NO_RESPONSE:
            day.no_response += 1
        elif outcome == FAILED:
            day.failed += 1
        elif outcome == SUPERSEDED:
            day.superseded += 1
        reported = _time(data.get("reported"))
        if outcome == CONFIRMED and reported is not None and self.on_confirmed is not None:
            self.on_confirmed(str(data.get("device_id") or ""), reported)
        command = self._find(context_id, entity_id, sent)
        if command is None:
            self.unpaired += 1
            return
        day.paired += 1
        set_message = _time(data.get("set_message"))
        gave_up = _time(data.get("gave_up"))
        stalls = list(self._stalls(command.sent - timedelta(seconds=RECENT_SECONDS)))
        # Home Assistant's own part: its turn, its own code, and the most a
        # stall can have held the command (rule LOOP-16).
        _, held = stall_overlap(stalls, command.sent + timedelta(seconds=command.turn), command.ended)
        waiting = max(0.0, (command.ended - command.sent).total_seconds() - command.turn - command.running)
        held = min(waiting, max(0.0, held - command.running))
        home = command.turn + command.running + held
        device: float | None = None
        held_answer = 0.0
        if reported is not None:
            if set_message is not None:
                device = (reported - set_message).total_seconds()
            else:
                device = (reported - sent).total_seconds() - home
            # A stall while the answer was on its way was Home Assistant's
            # time, not the device's: the answer waited to be read.
            waited_from = set_message if set_message is not None else command.ended
            _, held_answer = stall_overlap(stalls, waited_from, reported)
            device = max(0.0, device - held_answer)
            day.device_ms.append(round(device * 1000))
            if len(day.device_ms) > TIMES_KEPT:
                del day.device_ms[0]
        until = reported or gave_up or command.ended
        # A report stamped while Home Assistant was held reads late. Only an
        # answer that came is marked: no stall explains one that never came,
        # and a wait of a minute or five nearly always overlaps some stall.
        touched, touched_seconds = "", 0.0
        if outcome == CONFIRMED and reported is not None:
            touched, touched_seconds = stall_overlap(stalls, sent, reported)
        if touched_seconds > 0:
            day.touched_by_stall += 1
            if touched_seconds < HOLD_LENGTHS[0]:
                day.touched_under_half_second += 1
            elif touched_seconds < HOLD_LENGTHS[1]:
                day.touched_half_to_one_second += 1
            else:
                day.touched_one_second_or_more += 1
        tell = not (
            (outcome in (CONFIRMED, SUPERSEDED) and (device is None or device < TOLD_SECONDS))
            or outcome == SUPERSEDED
            or self.lines_today >= LINES_PER_DAY
        )
        waited = (gave_up - sent).total_seconds() if gave_up is not None else None
        late = reported is not None and (reported - sent).total_seconds() > CONTEXT_SECONDS
        usual = data.get("usual_ms")
        usual_ms = usual if isinstance(usual, int) and not isinstance(usual, bool) else None
        who = command.who()
        self._keep(
            Answer(
                dt_util.as_local(command.sent).date().isoformat(), dt_util.as_utc(sent).isoformat(), entity_id,
                str(data.get("device_id") or ""), integration, str(data.get("service") or ""), outcome, who,
                round(home * 1000), None if device is None else round(device * 1000), usual_ms,
                None if waited is None else round(waited * 1000),
                round(touched_seconds * 1000) if outcome == CONFIRMED and reported is not None else None,
                touched if touched_seconds > 0 else "", set_message is not None,
                str(data.get("upstream_down") or ""), late, tell,
                round(held * 1000), round(held_answer * 1000) if device is not None else None,
            )
        )
        if not tell:
            return
        self.lines_today += 1
        day.told += 1
        detail = "|".join(
            (
                entity_id, str(data.get("device_id") or ""), who, outcome,
                str(round(home * 1000)),
                "" if device is None else str(round(device * 1000)),
                "" if usual_ms is None else str(usual_ms),
                "" if waited is None else str(round(waited * 1000)),
                touched if touched_seconds > 0 else "",
                "1" if set_message is not None else "0",
                str(data.get("upstream_down") or ""),
                str(data.get("service") or ""),
                "1" if late else "0",
            )
        )
        # Kept in UTC, as every other line is; Device Sentinel's times
        # carry the house's own offset.
        self.on_line(RESPONSE, integration, detail, dt_util.as_utc(until))

    def _keep(self, answer: Answer) -> None:
        """Keep an answer for the next write; the oldest let go past the
        most kept."""
        self.unwritten.append(answer)
        if len(self.unwritten) > UNWRITTEN_AT_MOST:
            del self.unwritten[0]
            self.let_go += 1
        if self.on_alert is not None:
            with contextlib.suppress(Exception):
                self.on_alert(answer)
        if self.on_kept is not None:
            self.on_kept()

    # ------------------------------------------------------------- figures

    def as_dicts(self) -> dict[str, dict[str, Any]]:
        """Today's answers for the diagnostics download, by integration."""
        found: dict[str, dict[str, Any]] = {}
        for integration, day in sorted(self.today.items(), key=lambda item: -item[1].events):
            found[integration] = {
                "events": day.events,
                "paired": day.paired,
                "confirmed": day.confirmed,
                "no_response": day.no_response,
                "failed": day.failed,
                "superseded": day.superseded,
                "touched_by_stall": day.touched_by_stall,
                "touched_under_half_second": day.touched_under_half_second,
                "touched_half_to_one_second": day.touched_half_to_one_second,
                "touched_one_second_or_more": day.touched_one_second_or_more,
                "told": day.told,
                "device_ms_typical": round(statistics.median(day.device_ms)) if day.device_ms else None,
                "device_ms_longest": max(day.device_ms) if day.device_ms else None,
            }
        return found


def _time(value: Any) -> datetime | None:
    """A time as Device Sentinel sends it, ISO 8601 with its offset."""
    if not isinstance(value, str):
        return None
    parsed = dt_util.parse_datetime(value)
    if parsed is None or parsed.tzinfo is None:
        return None
    return parsed
