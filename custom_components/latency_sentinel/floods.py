# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/floods.py, Version: 0.1.4 (2026-12-27)

"""One entity sent command after command (rule LOOP-21).

An app, an automation or a script caught in a loop can send one entity
hundreds of commands in a few minutes. Each is kept on its own line, and
none of them says there were hundreds. So the commands to each entity in
the last minute are counted, and an entity sent more than anyone means to
send is told once as it begins and once when it is over, with how many
there were and who sent most of them.
"""

from __future__ import annotations

from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

# This many commands to one entity within a minute are a flood.
FLOOD_COMMANDS = 60
FLOOD_WINDOW = timedelta(seconds=60)
# How often a flood is looked at, to see whether it is over.
OVER_CHECK_SECONDS = 60
# The happenings kept (rule LOOP-21).
FLOOD = "command_flood"
FLOOD_OVER = "command_flood_over"
KINDS = (FLOOD, FLOOD_OVER)


@dataclass(slots=True)
class _Flood:
    """A flood going on, up to the last command that was still part of it."""

    integration: str
    device_id: str
    began: datetime
    last: datetime
    commands: int
    most_in_a_minute: int
    senders: Counter[str]
    # Those since `last`: part of it only if the flood goes on.
    after: list[str] = field(default_factory=list)


class FloodWatch:
    """Counts each entity's commands in the last minute, and tells a flood
    as it begins and when it is over. Everything runs on the event loop."""

    def __init__(self, hass: HomeAssistant, on_line: Callable[[str, str, str, datetime], None]) -> None:
        self.hass = hass
        self.on_line = on_line
        # Each entity's commands in the last minute: when, and who sent it.
        self._lately: dict[str, deque[tuple[datetime, str]]] = {}
        self._floods: dict[str, _Flood] = {}
        self._unsub: CALLBACK_TYPE | None = None

    def note(self, entity_id: str, integration: str, device_id: str, who: str, at: datetime) -> None:
        """Count one command to an entity."""
        lately = self._lately.get(entity_id)
        if lately is None:
            lately = self._lately[entity_id] = deque()
        lately.append((at, who))
        self._let_go(lately, at)
        flood = self._floods.get(entity_id)
        if flood is not None:
            flood.after.append(who)
            if len(lately) >= FLOOD_COMMANDS:
                flood.last = at
                flood.commands += len(flood.after)
                flood.senders.update(flood.after)
                flood.after.clear()
                flood.most_in_a_minute = max(flood.most_in_a_minute, len(lately))
        elif len(lately) >= FLOOD_COMMANDS:
            flood = self._floods[entity_id] = _Flood(
                integration, device_id, lately[0][0], at, len(lately), len(lately), Counter(w for _at, w in lately)
            )
            self.on_line(FLOOD, integration, self._detail(entity_id, flood), at)
            self._come_back()

    @staticmethod
    def _let_go(lately: deque[tuple[datetime, str]], now: datetime) -> None:
        """Forget the commands more than a minute old."""
        while lately and now - lately[0][0] > FLOOD_WINDOW:
            lately.popleft()

    @staticmethod
    def _detail(entity_id: str, flood: _Flood) -> str:
        """The flood as kept: the entity, its device, who sent most and
        how many of them, all of them, over how long in milliseconds, and
        the most in one minute."""
        who, sent = flood.senders.most_common(1)[0]
        lasted = round((flood.last - flood.began).total_seconds() * 1000)
        return f"{entity_id}|{flood.device_id}|{who}|{sent}|{flood.commands}|{lasted}|{flood.most_in_a_minute}"

    def _come_back(self) -> None:
        if self._unsub is None:
            self._unsub = async_call_later(self.hass, OVER_CHECK_SECONDS, self._check_over)

    @callback
    def _check_over(self, _now: datetime | None = None) -> None:
        """Tell each flood that is over, and forget the entities sent
        nothing in the last minute."""
        self._unsub = None
        now = dt_util.utcnow()
        for entity_id, lately in list(self._lately.items()):
            self._let_go(lately, now)
            if not lately:
                del self._lately[entity_id]
            flood = self._floods.get(entity_id)
            if flood is not None and len(lately) < FLOOD_COMMANDS:
                del self._floods[entity_id]
                self.on_line(FLOOD_OVER, flood.integration, self._detail(entity_id, flood), flood.last)
        if self._floods:
            self._come_back()

    def stop(self) -> None:
        """Forget everything: nothing is left scheduled."""
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        self._lately.clear()
        self._floods.clear()
