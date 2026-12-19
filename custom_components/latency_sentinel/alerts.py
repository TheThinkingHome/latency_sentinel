# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/alerts.py, Version: 0.0.8 (2026-12-19)

"""The alerts as events an automation can use (rule NOTE-05).

Each kind fires its own event, latency_sentinel_<kind>, when Alerts is
on, that kind's Event box is ticked, and the time is over its threshold:
for Device, Combined and Delayed, over that device's or automation's own
alert floor, moved by the percentage chosen (rule NOTE-04); for the
others, over the seconds chosen. Nothing fires while Home Assistant
starts or stops, or makes a backup, when the boxes to suppress them are
ticked. Quiet hours are for voice alone.

Each event carries names and times only, never what a command asked
for. A device or an automation with no normal yet, one new or used fewer
than ten times in seven days, fires nothing.

Each check is a handful of comparisons on something Latency Sentinel
already measured; the time it takes is added to Latency Sentinel's own.
"""

from __future__ import annotations

import time
from typing import Any

from homeassistant.core import CoreState, HomeAssistant, callback

from . import announcements
from .const import DOMAIN
from .normals import Normal

EVENT_PREFIX = f"{DOMAIN}_"


def event_type(kind: str) -> str:
    """The event fired for a kind."""
    return f"{EVENT_PREFIX}{kind}"


class Alerts:
    """Decides, for each thing measured, whether its kind's event fires."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.settings: dict[str, Any] = announcements.defaults()
        # Each learned kind's normals, by entity, from yesterday.
        self.normals: dict[str, dict[str, Normal]] = {}
        self.normals_from: str | None = None
        self.backing_up = False
        self.fired: dict[str, int] = {}
        self.processor_seconds = 0.0

    # ------------------------------------------------------------ deciding

    def _wanted(self, kind: str) -> dict[str, Any] | None:
        """The kind's settings when its event is chosen and nothing
        suppresses it, else None."""
        chosen = self.settings
        if not chosen.get("on"):
            return None
        settings = chosen["kinds"].get(kind)
        if not settings or not settings.get("event"):
            return None
        if chosen.get("suppress_restarts") and self.hass.state is not CoreState.running:
            return None
        if chosen.get("suppress_backups") and self.backing_up:
            return None
        return settings

    def _over_floor(self, kind: str, key: str, seconds: float | None) -> tuple[float, Normal] | None:
        """The alert floor passed, and the normal, or None."""
        settings = self._wanted(kind)
        if settings is None or seconds is None:
            return None
        normal = self.normals.get(kind, {}).get(key)
        if normal is None:
            return None
        floor = normal.alert_floor(settings.get("event_percent") or 0.0)
        return (floor, normal) if seconds >= floor else None

    def _over_seconds(self, kind: str, seconds: float) -> bool:
        settings = self._wanted(kind)
        return settings is not None and settings.get("event_over") is not None and seconds >= settings["event_over"]

    def _fire(self, kind: str, data: dict[str, Any]) -> None:
        self.fired[kind] = self.fired.get(kind, 0) + 1
        self.hass.bus.async_fire(event_type(kind), data)

    def _name(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        return str(state.attributes.get("friendly_name") or entity_id) if state is not None else entity_id

    # ------------------------------------------------------------- hearing

    @callback
    def answer(self, answer: Any) -> None:
        """Device Sentinel timed a device's answer: Device and Combined
        Latency."""
        started = time.perf_counter()
        if answer.device_ms is not None and answer.device_ms > 0:
            device = answer.device_ms / 1000
            combined = (answer.home_ms + answer.device_ms) / 1000
            for kind, seconds in (("device_latency", device), ("combined_latency", combined)):
                found = self._over_floor(kind, answer.entity_id, seconds)
                if found is not None:
                    floor, normal = found
                    self._fire(kind, {
                        "entity_id": answer.entity_id,
                        "name": self._name(answer.entity_id),
                        "seconds": round(seconds, 3),
                        "home_assistant_seconds": round(answer.home_ms / 1000, 3),
                        "device_seconds": round(device, 3),
                        "alert_floor_seconds": round(floor, 3),
                        "typical_seconds": round(normal.typical, 3),
                        "sent_by": answer.who,
                    })
        self.processor_seconds += time.perf_counter() - started

    @callback
    def command(self, command: Any) -> None:
        """Home Assistant held a command before it left: Command Latency."""
        started = time.perf_counter()
        held = command.held_ms / 1000
        if self._over_seconds("command_latency", held):
            self._fire("command_latency", {
                "entity_id": command.entity_id,
                "name": self._name(command.entity_id),
                "seconds": round(held, 3),
                "held_by": command.held_by,
                "sent_by": command.who,
            })
        self.processor_seconds += time.perf_counter() - started

    @callback
    def stall(self, stall: Any) -> None:
        """Home Assistant froze: Home Assistant Latency. A wait for the
        workers is not a freeze (rule LOOP-13)."""
        started = time.perf_counter()
        if stall.seen_by != "workers" and self._over_seconds("home_assistant_latency", stall.seconds):
            self._fire("home_assistant_latency", {
                "seconds": round(stall.seconds, 3),
                "caused_by": stall.cause.integration or "",
            })
        self.processor_seconds += time.perf_counter() - started

    @callback
    def run(self, run: Any) -> None:
        """An automation or script finished: Delayed, against its own
        alert floor, and Delaying Others, by the longest stall its own
        step caused."""
        started = time.perf_counter()
        found = self._over_floor("automations_delayed", run.entity_id, run.own_seconds)
        if found is not None:
            floor, normal = found
            self._fire("automations_delayed", {
                "entity_id": run.entity_id,
                "name": run.name,
                "seconds": round(run.own_seconds, 3),
                "alert_floor_seconds": round(floor, 3),
                "typical_seconds": round(normal.typical, 3),
                "held_by": list(run.delayed_by),
            })
        if run.delaying:
            held = announcements.own_hold(run.held)
            if self._over_seconds("automations_delaying", held):
                self._fire("automations_delaying", {
                    "entity_id": run.entity_id,
                    "name": run.name,
                    "seconds": round(held, 3),
                    "caused_by": list(run.delaying),
                })
        self.processor_seconds += time.perf_counter() - started

    @callback
    def update(self, slow: bool, integration: str, name: str, seconds: float | None, usual: float | None) -> None:
        """An integration's updates turned slow, or came back to their
        usual pace: Slow Updates, once at each."""
        started = time.perf_counter()
        if self._wanted("slow_updates") is not None:
            self._fire("slow_updates", {
                "integration": integration,
                "name": name,
                "state": "slow" if slow else "usual",
                "seconds": None if seconds is None else round(seconds, 3),
                "usual_seconds": None if usual is None else round(usual, 3),
            })
        self.processor_seconds += time.perf_counter() - started

    def as_dict(self) -> dict[str, Any]:
        """For the diagnostics download."""
        return {
            "normals_from": self.normals_from,
            "with_normal": {kind: len(found) for kind, found in self.normals.items()},
            "fired_since_start": dict(self.fired),
            "processor_seconds": round(self.processor_seconds, 6),
        }
