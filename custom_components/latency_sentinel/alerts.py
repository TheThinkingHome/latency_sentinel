# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/alerts.py, Version: 0.0.8 (2026-12-19)

"""The alerts as events an automation can use, and spoken (rules NOTE-05,
NOTE-06).

Each kind fires its own event, latency_sentinel_<kind>, when Alerts is
on, that kind's Event box is ticked, and the time is over its threshold:
for Device, Combined and Delayed, over that device's or automation's own
alert floor, moved by the percentage chosen (rule NOTE-04); for the
others, over the seconds chosen. Each is spoken the same way, by its
Voice box and threshold, on every voice assistant and speaker ticked,
outside the quiet hours, and no more than once in the minutes chosen.
Nothing is told while Home Assistant starts or stops, or makes a backup,
when the boxes to suppress them are ticked.

Each event carries names and times only, never what a command asked
for. A device or an automation with no normal yet, one new or used fewer
than ten times in seven days, is never told.

What Latency Sentinel itself says takes time on the speaker: a voice
assistant can take 12 seconds to speak. So a command or answer of a
speaker it spoke on in the last SPOKEN_SECONDS is never told, or one
alert would set off the next.

Each check is a handful of comparisons on something Latency Sentinel
already measured; the time it takes is added to Latency Sentinel's own.
Speaking is sent to Home Assistant and never waited for.
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from homeassistant.core import Context, CoreState, HomeAssistant, callback
from homeassistant.loader import async_get_loaded_integration
from homeassistant.util import dt as dt_util

from . import announcements
from .const import DOMAIN, LOGGER
from .normals import Normal

EVENT_PREFIX = f"{DOMAIN}_"
# A speaker's own commands and answers this long after it was spoken on
# are its own announcement's.
SPOKEN_SECONDS = 120
SIDES = ("event", "voice")


def event_type(kind: str) -> str:
    """The event fired for a kind."""
    return f"{EVENT_PREFIX}{kind}"


def seconds_words(seconds: float) -> str:
    """Seconds as spoken: one decimal from a second, two below."""
    return f"{seconds:.1f}" if seconds >= 1 else f"{seconds:.2f}"


def quiet(now: datetime, quiet_from: str, quiet_to: str) -> bool:
    """Whether a local time falls in the quiet hours, across midnight too.
    The same time at both ends means no quiet hours."""
    at = now.strftime("%H:%M")
    if quiet_from == quiet_to:
        return False
    if quiet_from < quiet_to:
        return quiet_from <= at < quiet_to
    return at >= quiet_from or at < quiet_to


@callback
def speech_engines(hass: HomeAssistant) -> list[dict[str, str]]:
    """The text-to-speech engines a speaker can speak with, by name."""
    found = [
        {"entity_id": state.entity_id, "name": str(state.attributes.get("friendly_name") or state.entity_id)}
        for state in hass.states.async_all("tts")
    ]
    return sorted(found, key=lambda one: (one["name"].casefold(), one["entity_id"]))


class Alerts:
    """Decides, for each thing measured, whether its kind is told."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.settings: dict[str, Any] = announcements.defaults()
        # Each learned kind's normals, by entity, from yesterday.
        self.normals: dict[str, dict[str, Normal]] = {}
        self.normals_from: str | None = None
        self.backing_up = False
        self.fired: dict[str, int] = {}
        self.spoken: dict[str, int] = {}
        self.spoken_failed = 0
        # When each kind was last spoken, and how many were held back since.
        self._last_spoken: dict[str, float] = {}
        self._held_back: dict[str, int] = {}
        # Each speaker spoken on, and when.
        self._spoken_on: dict[str, float] = {}
        self.processor_seconds = 0.0

    # ------------------------------------------------------------ deciding

    def _kind(self, kind: str) -> dict[str, Any] | None:
        """The kind's settings when Alerts is on and nothing suppresses
        it, else None."""
        chosen = self.settings
        if not chosen.get("on"):
            return None
        settings = chosen["kinds"].get(kind)
        if not settings or not (settings.get("event") or settings.get("voice")):
            return None
        if chosen.get("suppress_restarts") and self.hass.state is not CoreState.running:
            return None
        if chosen.get("suppress_backups") and self.backing_up:
            return None
        return settings

    def _over_floor(self, kind: str, key: str, seconds: float | None) -> tuple[list[str], float, Normal] | None:
        """The sides whose alert floor is passed, the event's floor and the
        normal, or None."""
        settings = self._kind(kind)
        if settings is None or seconds is None:
            return None
        normal = self.normals.get(kind, {}).get(key)
        if normal is None:
            return None
        sides = [
            side for side in SIDES
            if settings.get(side) and seconds >= normal.alert_floor(settings.get(f"{side}_percent") or 0.0)
        ]
        return (sides, normal.alert_floor(settings.get("event_percent") or 0.0), normal) if sides else None

    def _over_seconds(self, kind: str, seconds: float) -> list[str]:
        settings = self._kind(kind)
        if settings is None:
            return []
        return [
            side for side in SIDES
            if settings.get(side) and settings.get(f"{side}_over") is not None and seconds >= settings[f"{side}_over"]
        ]

    def _every(self, kind: str) -> list[str]:
        """Sides of a kind told at each change, with no threshold."""
        settings = self._kind(kind)
        return [side for side in SIDES if settings and settings.get(side)]

    def _tell(self, kind: str, sides: list[str], data: dict[str, Any], words: str) -> None:
        if "event" in sides:
            self.fired[kind] = self.fired.get(kind, 0) + 1
            self.hass.bus.async_fire(event_type(kind), data)
        if "voice" in sides:
            self._speak(kind, words)

    def _own(self, entity_id: str) -> bool:
        """Whether a command or answer is Latency Sentinel's own speaking."""
        spoken = self._spoken_on.get(entity_id)
        return spoken is not None and time.monotonic() - spoken < SPOKEN_SECONDS

    def _name(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        return str(state.attributes.get("friendly_name") or entity_id) if state is not None else entity_id

    def _integration_name(self, domain: str) -> str:
        try:
            return async_get_loaded_integration(self.hass, domain).name
        except Exception:  # noqa: BLE001 - a name not known is said as its domain
            return domain

    # ------------------------------------------------------------ speaking

    def _speak(self, kind: str, words: str) -> None:
        """Say it on each speaker ticked, outside the quiet hours, at most
        once in the minutes chosen; one held back is counted into the next
        (rule NOTE-06)."""
        chosen = self.settings
        speakers = list(chosen.get("speakers") or [])
        if not speakers or quiet(dt_util.now(), chosen["quiet_from"], chosen["quiet_to"]):
            return
        now = time.monotonic()
        every = (chosen.get("speak_every_minutes") or 0) * 60
        last = self._last_spoken.get(kind)
        if every and last is not None and now - last < every:
            self._held_back[kind] = self._held_back.get(kind, 0) + 1
            return
        held = self._held_back.pop(kind, 0)
        if held:
            words = f"{words} And {held} more since."
        self._last_spoken[kind] = now
        self.spoken[kind] = self.spoken.get(kind, 0) + 1
        satellites = [one for one in speakers if one.startswith("assist_satellite.")]
        players = [one for one in speakers if one.startswith("media_player.")]
        engine = chosen.get("speak_with") or next((one["entity_id"] for one in speech_engines(self.hass)), "")
        if not engine:
            players = []
        for one in (*satellites, *players):
            self._spoken_on[one] = now
        context = Context()
        if satellites:
            self._send("assist_satellite", "announce", {"entity_id": satellites, "message": words}, context)
        if players:
            self._send("tts", "speak", {"entity_id": engine, "media_player_entity_id": players, "message": words}, context)

    def _send(self, domain: str, service: str, data: dict[str, Any], context: Context) -> None:
        async def call() -> None:
            try:
                await self.hass.services.async_call(domain, service, data, blocking=True, context=context)
            except Exception:  # noqa: BLE001 - a speaker that cannot speak never stops the watch
                self.spoken_failed += 1
                LOGGER.debug("Could not speak an alert with %s.%s", domain, service, exc_info=True)

        self.hass.async_create_background_task(call(), f"{DOMAIN} speak")

    # ------------------------------------------------------------- hearing

    @callback
    def answer(self, answer: Any) -> None:
        """Device Sentinel timed a device's answer: Device and Combined
        Latency."""
        started = time.perf_counter()
        if answer.device_ms is not None and answer.device_ms > 0 and not self._own(answer.entity_id):
            device = answer.device_ms / 1000
            combined = (answer.home_ms + answer.device_ms) / 1000
            name = self._name(answer.entity_id)
            for kind, seconds, words in (
                ("device_latency", device, f"{name} took {seconds_words(device)} seconds."),
                ("combined_latency", combined,
                 f"{name} took {seconds_words(combined)} seconds, Home Assistant and the device together."),
            ):
                found = self._over_floor(kind, answer.entity_id, seconds)
                if found is not None:
                    sides, floor, normal = found
                    self._tell(kind, sides, {
                        "entity_id": answer.entity_id,
                        "name": name,
                        "seconds": round(seconds, 3),
                        "home_assistant_seconds": round(answer.home_ms / 1000, 3),
                        "device_seconds": round(device, 3),
                        "alert_floor_seconds": round(floor, 3),
                        "typical_seconds": round(normal.typical, 3),
                        "sent_by": answer.who,
                    }, words)
        self.processor_seconds += time.perf_counter() - started

    @callback
    def command(self, command: Any) -> None:
        """Home Assistant held a command before it left: Command Latency."""
        started = time.perf_counter()
        held = command.held_ms / 1000
        sides = [] if self._own(command.entity_id) else self._over_seconds("command_latency", held)
        if sides:
            name = self._name(command.entity_id)
            self._tell("command_latency", sides, {
                "entity_id": command.entity_id,
                "name": name,
                "seconds": round(held, 3),
                "held_by": command.held_by,
                "sent_by": command.who,
            }, f"Home Assistant held {name} for {seconds_words(held)} seconds.")
        self.processor_seconds += time.perf_counter() - started

    @callback
    def stall(self, stall: Any) -> None:
        """Home Assistant froze: Home Assistant Latency. A wait for the
        workers is not a freeze (rule LOOP-13)."""
        started = time.perf_counter()
        sides = [] if stall.seen_by == "workers" else self._over_seconds("home_assistant_latency", stall.seconds)
        if sides:
            caused = stall.cause.integration or ""
            words = f"Home Assistant froze for {seconds_words(stall.seconds)} seconds"
            words += f", caused by {self._integration_name(caused)}." if caused else "."
            self._tell("home_assistant_latency", sides, {
                "seconds": round(stall.seconds, 3),
                "caused_by": caused,
            }, words)
        self.processor_seconds += time.perf_counter() - started

    @callback
    def run(self, run: Any) -> None:
        """An automation or script finished: Delayed, against its own
        alert floor, and Delaying Others, by the longest stall its own
        step caused."""
        started = time.perf_counter()
        found = self._over_floor("automations_delayed", run.entity_id, run.own_seconds)
        if found is not None:
            sides, floor, normal = found
            self._tell("automations_delayed", sides, {
                "entity_id": run.entity_id,
                "name": run.name,
                "seconds": round(run.own_seconds, 3),
                "alert_floor_seconds": round(floor, 3),
                "typical_seconds": round(normal.typical, 3),
                "held_by": list(run.delayed_by),
            }, f"{run.name} took {seconds_words(run.own_seconds)} seconds.")
        if run.delaying:
            held = announcements.own_hold(run.held)
            sides = self._over_seconds("automations_delaying", held)
            if sides:
                self._tell("automations_delaying", sides, {
                    "entity_id": run.entity_id,
                    "name": run.name,
                    "seconds": round(held, 3),
                    "caused_by": list(run.delaying),
                }, f"{run.name} froze Home Assistant for {seconds_words(held)} seconds.")
        self.processor_seconds += time.perf_counter() - started

    @callback
    def update(self, slow: bool, integration: str, name: str, seconds: float | None, usual: float | None) -> None:
        """An integration's updates turned slow, or came back to their
        usual pace: Slow Updates, once at each."""
        started = time.perf_counter()
        sides = self._every("slow_updates")
        if sides:
            self._tell("slow_updates", sides, {
                "integration": integration,
                "name": name,
                "state": "slow" if slow else "usual",
                "seconds": None if seconds is None else round(seconds, 3),
                "usual_seconds": None if usual is None else round(usual, 3),
            }, f"{name} updates are slow." if slow else f"{name} updates are back to their usual pace.")
        self.processor_seconds += time.perf_counter() - started

    def as_dict(self) -> dict[str, Any]:
        """For the diagnostics download."""
        return {
            "normals_from": self.normals_from,
            "with_normal": {kind: len(found) for kind, found in self.normals.items()},
            "fired_since_start": dict(self.fired),
            "spoken_since_start": dict(self.spoken),
            "spoken_held_back": dict(self._held_back),
            "speaking_failed": self.spoken_failed,
            "processor_seconds": round(self.processor_seconds, 6),
        }
