# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/alerts.py, Version: 0.1.0 (2026-12-24), build 3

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

import asyncio
import time
from typing import Any

from homeassistant.core import Context, CoreState, HomeAssistant, callback
from homeassistant.loader import async_get_loaded_integration
from homeassistant.util import dt as dt_util

from . import announcements
from .announcements import quiet
from .cause import EVENT_LOOP, FINISHED_WORK, MANY
from .const import DOMAIN, LOGGER
from .normals import Normal

EVENT_PREFIX = f"{DOMAIN}_"
# A speaker's own commands and answers this long after it was spoken on
# are its own announcement's.
SPOKEN_SECONDS = 120
SIDES = ("event", "voice")
# A speaker that has not finished in this long is given up on.
SPEAK_TIMEOUT_SECONDS = 30
# A backup Home Assistant never said had ended stops holding alerts back
# after this long.
BACKUP_HOLDS_AT_MOST_SECONDS = 2 * 3600
# Never spoken while Home Assistant is going down, whatever the boxes say.
GOING_DOWN = frozenset({CoreState.stopping, CoreState.final_write, CoreState.stopped, CoreState.not_running})
TEST_EVENT = f"{EVENT_PREFIX}test"
# Causes that are not an integration, as the dashboard says them, aloud.
SAID_NOT_INTEGRATIONS = {
    "python": "Python garbage collection",
    "homeassistant": "Home Assistant",
    "another_thread": "code outside the event loop",
    "paused": "a pause of all of Home Assistant",
    EVENT_LOOP: "Python's own event loop",
    FINISHED_WORK: "clearing up finished work",
    MANY: "many sources",
}
TEST_WORDS = "This is a test alert from Latency Sentinel."


def event_type(kind: str) -> str:
    """The event fired for a kind."""
    return f"{EVENT_PREFIX}{kind}"


def seconds_words(seconds: float) -> str:
    """Seconds as spoken: one decimal from a second, two below."""
    return f"{seconds:.1f}" if seconds >= 1 else f"{seconds:.2f}"


def _whole_words(seconds: float) -> str:
    """An interval as spoken: whole seconds when it is whole."""
    return f"{seconds:.0f}" if float(seconds).is_integer() else seconds_words(seconds)


def slow_words(name: str, seconds: float | None, usual: float | None, interval: float | None) -> str:
    """An integration's updates turned slow, with how slow (rule NOTE-08):
    the last update's time, the usual time, and how often it updates."""
    words = f"{name} updates are slow."
    if seconds is None:
        return words
    words += f" The last took {seconds_words(seconds)} seconds"
    if usual is not None:
        words += f"; they usually take {seconds_words(usual)}"
        if interval is not None:
            words += f", every {_whole_words(interval)} seconds"
    elif interval is not None:
        words += f", longer than its {_whole_words(interval)}-second interval"
    return words + "."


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
        self._backup_since: float | None = None
        self.fired: dict[str, int] = {}
        self.spoken: dict[str, int] = {}
        self.spoken_failed = 0
        # When each kind was last spoken, and how many were held back since.
        self._last_spoken: dict[str, float] = {}
        self._held_back: dict[str, int] = {}
        # Each speaker spoken on, and when.
        self._spoken_on: dict[str, float] = {}
        # One announcement at a time; what comes meanwhile waits, and is
        # said as the newest with how many more (rule NOTE-06).
        self._speaking = False
        self._waiting: list[str] = []
        self.processor_seconds = 0.0

    @property
    def backing_up(self) -> bool:
        """Whether Home Assistant is making a backup, for at most
        BACKUP_HOLDS_AT_MOST_SECONDS."""
        since = self._backup_since
        return since is not None and time.monotonic() - since < BACKUP_HOLDS_AT_MOST_SECONDS

    @backing_up.setter
    def backing_up(self, value: bool) -> None:
        self._backup_since = time.monotonic() if value else None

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

    def _tell(self, kind: str, sides: list[str], data: dict[str, Any], words: str, speak: bool = True) -> bool:
        """Fire the event and speak, as chosen; whether the voice side
        passed."""
        if "event" in sides:
            self.fired[kind] = self.fired.get(kind, 0) + 1
            self.hass.bus.async_fire(event_type(kind), data)
        if "voice" in sides and speak:
            self._speak(kind, words)
        return "voice" in sides

    def _own(self, entity_id: str) -> bool:
        """Whether a command or answer is Latency Sentinel's own speaking."""
        spoken = self._spoken_on.get(entity_id)
        return spoken is not None and time.monotonic() - spoken < SPOKEN_SECONDS

    def _name(self, entity_id: str) -> str:
        """The name Home Assistant shows, never the entity id where it has
        one."""
        state = self.hass.states.get(entity_id)
        return state.name if state is not None else entity_id

    def _integration_name(self, domain: str) -> str:
        """A cause or integration as said aloud: the dashboard's words for a
        cause that is no integration, else Home Assistant's name for it,
        else its domain in words (rule NOTE-06)."""
        if domain in SAID_NOT_INTEGRATIONS:
            return SAID_NOT_INTEGRATIONS[domain]
        try:
            return async_get_loaded_integration(self.hass, domain).name
        except Exception:  # noqa: BLE001 - a name not known is said as its domain, in words
            return domain.replace("_", " ")

    # ------------------------------------------------------------ speaking

    def _speak(self, kind: str, words: str) -> None:
        """Say it on each speaker ticked, outside the quiet hours and never
        while Home Assistant goes down, at most once in the minutes chosen;
        one held back is counted into the next (rule NOTE-06)."""
        chosen = self.settings
        if not chosen.get("speakers") or self.hass.state in GOING_DOWN:
            return
        if quiet(dt_util.now(), chosen["quiet_from"], chosen["quiet_to"]):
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
        self._say(words)

    def _say(self, words: str) -> None:
        """One announcement at a time: what comes while one is spoken waits
        for it, and the newest is said with how many more came."""
        if self._speaking:
            self._waiting.append(words)
            return
        self._speaking = True
        self.hass.async_create_background_task(self._async_say(words), f"{DOMAIN} speak")

    async def _async_say(self, words: str) -> None:
        try:
            await asyncio.gather(*(
                self._async_one(entity_id, words, failed_count=True) for entity_id in self._speakers()
            ))
        finally:
            self._speaking = False
            if self._waiting and self.hass.state not in GOING_DOWN:
                waited, self._waiting = self._waiting, []
                more = len(waited) - 1
                self._say(f"{waited[-1]} And {more} more since." if more else waited[-1])
            self._waiting = []

    def _speakers(self) -> list[str]:
        """The speakers ticked that can speak: a media player only when
        there is an engine to speak with."""
        engine = self._engine()
        return [
            one for one in self.settings.get("speakers") or ()
            if one.startswith("assist_satellite.") or (engine and one.startswith("media_player."))
        ]

    def _engine(self) -> str:
        return self.settings.get("speak_with") or next(
            (one["entity_id"] for one in speech_engines(self.hass)), ""
        )

    async def _async_one(self, entity_id: str, words: str, failed_count: bool) -> str | None:
        """Speak on one speaker; None when it spoke, else why it could not."""
        self._spoken_on[entity_id] = time.monotonic()
        if entity_id.startswith("assist_satellite."):
            domain, service, data = "assist_satellite", "announce", {"entity_id": entity_id, "message": words}
        else:
            engine = self._engine()
            if not engine:
                return "no text-to-speech engine"
            domain, service, data = "tts", "speak", {
                "entity_id": engine, "media_player_entity_id": entity_id, "message": words,
            }
        try:
            async with asyncio.timeout(SPEAK_TIMEOUT_SECONDS):
                await self.hass.services.async_call(domain, service, data, blocking=True, context=Context())
        except TimeoutError:
            why = f"no answer in {SPEAK_TIMEOUT_SECONDS} seconds"
        except Exception as err:  # noqa: BLE001 - a speaker that cannot speak never stops the watch
            LOGGER.debug("Could not speak on %s", entity_id, exc_info=True)
            why = str(err) or type(err).__name__
        else:
            return None
        if failed_count:
            self.spoken_failed += 1
        return why

    async def async_test(self) -> dict[str, Any]:
        """The Send Test Alert button (rule NOTE-07): said on each speaker
        ticked, whatever the On switch, the quiet hours or the minutes say,
        and fired as its own event; each speaker's result."""
        speakers = list(self.settings.get("speakers") or ())
        engine = self._engine()
        self.hass.bus.async_fire(TEST_EVENT, {"speakers": speakers, "engine": engine})
        results = await asyncio.gather(*(self._async_one(one, TEST_WORDS, failed_count=False) for one in speakers))
        return {
            "engine": engine,
            "speakers": [
                {"entity_id": one, "name": self._name(one), "spoke": why is None, "why": why}
                for one, why in zip(speakers, results, strict=True)
            ],
        }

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
            voiced: list[str] = []
            for kind, seconds in (("device_latency", device), ("combined_latency", combined)):
                found = self._over_floor(kind, answer.entity_id, seconds)
                if found is not None:
                    sides, floor, normal = found
                    # Spoken once below, whichever passed.
                    if self._tell(kind, sides, {
                        "entity_id": answer.entity_id,
                        "name": name,
                        "seconds": round(seconds, 3),
                        "home_assistant_seconds": round(answer.home_ms / 1000, 3),
                        "device_seconds": round(device, 3),
                        "alert_floor_seconds": round(floor, 3),
                        "typical_seconds": round(normal.typical, 3),
                        "sent_by": answer.who,
                    }, "", speak=False):
                        voiced.append(kind)
            # One answer is said once: both passing, the whole time and the
            # device's part of it (rule NOTE-06).
            # Where the device's part reads the same as the whole, Home
            # Assistant's part is too small to say.
            if voiced == ["device_latency", "combined_latency"] and seconds_words(device) == seconds_words(combined):
                self._speak("combined_latency", f"{name} took {seconds_words(combined)} seconds.")
            elif voiced == ["device_latency", "combined_latency"]:
                self._speak("combined_latency",
                            f"{name} took {seconds_words(combined)} seconds, {seconds_words(device)} of it the device.")
            elif voiced == ["device_latency"]:
                self._speak("device_latency", f"{name} took {seconds_words(device)} seconds.")
            elif voiced == ["combined_latency"]:
                self._speak("combined_latency",
                            f"{name} took {seconds_words(combined)} seconds, Home Assistant and the device together.")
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
            said = self._integration_name(caused) if caused and caused != "unknown" else ""
            words = f"Home Assistant froze for {seconds_words(stall.seconds)} seconds"
            words += f", caused by {said}." if said else "."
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
        # A script another run called is told through that run, whose time
        # holds it, so one slow moment is told once (rule NOTE-05).
        found = None if run.called_by else self._over_floor("automations_delayed", run.entity_id, run.own_seconds)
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
    def update(
        self, slow: bool, integration: str, name: str, seconds: float | None, usual: float | None,
        interval: float | None = None, slow_updates: int | None = None,
    ) -> None:
        """An integration's updates turned slow, said with how slow; or came
        back to their usual pace, an event only, never said aloud (rule
        NOTE-08)."""
        started = time.perf_counter()
        sides = self._every("slow_updates")
        # An update with no name of its own is said by its integration's.
        name = name or self._integration_name(integration)
        if sides:
            data: dict[str, Any] = {
                "integration": integration,
                "name": name,
                "state": "slow" if slow else "usual",
                "seconds": None if seconds is None else round(seconds, 3),
                "usual_seconds": None if usual is None else round(usual, 3),
                "interval_seconds": None if interval is None else round(interval, 3),
            }
            if not slow:
                data["slow_updates"] = slow_updates
            self._tell("slow_updates", sides, data, slow_words(name, seconds, usual, interval), speak=slow)
        self.processor_seconds += time.perf_counter() - started

    def as_dict(self) -> dict[str, Any]:
        """For the diagnostics download."""
        return {
            "normals_from": self.normals_from,
            "with_normal": {kind: len(found) for kind, found in self.normals.items()},
            "fired_since_start": dict(self.fired),
            "spoken_since_start": dict(self.spoken),
            "spoken_held_back": dict(self._held_back),
            "waiting_to_be_spoken": len(self._waiting),
            "speaking_failed": self.spoken_failed,
            "processor_seconds": round(self.processor_seconds, 6),
        }
