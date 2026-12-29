# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/announcements.py, Version: 1.5.1 (2026-12-29)

"""What the user wants told, and when (rule NOTE-01).

Each kind of slow moment can be sent as an event an automation can use,
spoken on a voice assistant, both, or neither. Device, Combined and
Delayed are judged against each device's or automation's own normal,
moved by a percentage the person chooses (rule NOTE-04); the others,
whose normal is no wait at all, by a number of seconds. Spoken ones keep
quiet between the quiet hours. Nothing is chosen until the user chooses
it, so a house that chooses nothing pays nothing for it.

The settings are kept in the entry's options beside the others; a
change to them alone takes effect without setting Latency Sentinel up
again.

How often each choice would have fired is counted from yesterday's
rows in the database, in a worker thread, so the user sees the cost
of a threshold before choosing it.
"""

from __future__ import annotations

import copy
import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import probatio as vol
from homeassistant.util import dt as dt_util

from .normals import Normal

# The key in the entry's options.
CONF_ANNOUNCEMENTS = "announcements"


@dataclass(frozen=True)
class Kind:
    """One kind that can be told: its key, and the default thresholds in
    seconds, or None where it has none. A learned kind is judged against
    each one's own alert floor, moved by a percentage, instead."""

    key: str
    event_over: float | None
    voice_over: float | None
    learned: bool = False


KINDS: tuple[Kind, ...] = (
    Kind("device_latency", None, None, learned=True),
    Kind("command_latency", 1.0, 3.0),
    Kind("combined_latency", None, None, learned=True),
    Kind("home_assistant_latency", 1.0, 3.0),
    Kind("automations_delayed", None, None, learned=True),
    Kind("automations_delaying", 1.0, 3.0),
    Kind("slow_updates", None, None),
)
KIND_KEYS = tuple(kind.key for kind in KINDS)
LEARNED = frozenset(kind.key for kind in KINDS if kind.learned)
# A threshold in seconds can be set from a tenth of a second to five
# minutes. A percentage has no limit but the floors (rule NOTE-04): lower
# than -100 % reads as -100 %.
THRESHOLD_RANGE = (0.1, 300.0)
PERCENT_LOWEST = -100.0
# The most speakers one alert is spoken on.
SPEAKERS_MOST = 50
# The longest a kind can be kept quiet after it is spoken: a day.
SPEAK_EVERY_MOST = 1440
# How many of yesterday's times that stood out are listed for each kind.
STOOD_OUT_LISTED = 50
DEFAULT_QUIET = ("22:00", "07:00")


def defaults() -> dict[str, Any]:
    """Every kind off, nothing chosen to speak on."""
    return {
        "on": False,
        "speakers": [],
        "quiet_from": DEFAULT_QUIET[0],
        "quiet_to": DEFAULT_QUIET[1],
        "suppress_restarts": True,
        "suppress_backups": True,
        # The text-to-speech engine a media player speaks with; empty takes
        # the first there is. Voice assistants need none (rule NOTE-06).
        "speak_with": "",
        # Each kind spoken at most once in this many minutes; 0, no limit.
        "speak_every_minutes": 0,
        "kinds": {
            kind.key: {
                "event": False, "event_over": kind.event_over, "voice": False, "voice_over": kind.voice_over,
                "event_percent": 0.0 if kind.learned else None, "voice_percent": 0.0 if kind.learned else None,
            }
            for kind in KINDS
        },
    }


def _time(value: Any) -> str:
    """A clock time, HH:MM, 00:00 to 23:59."""
    text = str(value)
    try:
        datetime.strptime(text, "%H:%M")
    except ValueError as err:
        raise vol.Invalid("expected a time as HH:MM") from err
    return text


def quiet(now: datetime, quiet_from: str, quiet_to: str) -> bool:
    """Whether a local time falls in the quiet hours, across midnight too.
    The same time at both ends means no quiet hours."""
    at = now.strftime("%H:%M")
    if quiet_from == quiet_to:
        return False
    if quiet_from < quiet_to:
        return quiet_from <= at < quiet_to
    return at >= quiet_from or at < quiet_to


def _percent(value: Any) -> float:
    """A percentage, any finite number; below PERCENT_LOWEST reads as it.
    A true or false is not a number."""
    if isinstance(value, bool):
        raise vol.Invalid("expected a number")
    number = float(value)
    if not math.isfinite(number):
        raise vol.Invalid("expected a number")
    return max(number, PERCENT_LOWEST)


_THRESHOLD = vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=THRESHOLD_RANGE[0], max=THRESHOLD_RANGE[1])))
_PERCENT = vol.Any(None, _percent)
_KIND = vol.Schema({
    vol.Required("event"): bool,
    vol.Required("event_over"): _THRESHOLD,
    vol.Required("voice"): bool,
    vol.Required("voice_over"): _THRESHOLD,
    vol.Optional("event_percent"): _PERCENT,
    vol.Optional("voice_percent"): _PERCENT,
})
SCHEMA = vol.Schema({
    vol.Required("on"): bool,
    vol.Required("speakers"): vol.All(
        [vol.All(str, vol.Match(r"^(media_player|assist_satellite)\.[a-z0-9_]+$"))],
        vol.Length(max=SPEAKERS_MOST), lambda chosen: list(dict.fromkeys(chosen)),
    ),
    vol.Required("quiet_from"): _time,
    vol.Required("quiet_to"): _time,
    vol.Required("suppress_restarts"): bool,
    vol.Required("suppress_backups"): bool,
    vol.Optional("speak_with"): vol.All(str, vol.Match(r"^(tts\.[a-z0-9_]+)?$")),
    vol.Optional("speak_every_minutes"): vol.All(vol.Coerce(int), vol.Range(min=0, max=SPEAK_EVERY_MOST)),
    vol.Required("kinds"): vol.Schema({vol.Optional(key): _KIND for key in KIND_KEYS}),
})


def settings(options: dict[str, Any]) -> dict[str, Any]:
    """The settings kept, over the defaults: a kind added in a later
    release starts off, and one no longer offered is dropped."""
    chosen = defaults()
    kept = options.get(CONF_ANNOUNCEMENTS)
    if not isinstance(kept, dict):
        return chosen
    for key in (
        "on", "speakers", "quiet_from", "quiet_to", "suppress_restarts", "suppress_backups", "speak_with",
        "speak_every_minutes",
    ):
        if key in kept:
            chosen[key] = kept[key]
    for key, kind in (kept.get("kinds") or {}).items():
        if key in chosen["kinds"] and isinstance(kind, dict):
            chosen["kinds"][key].update({name: kind[name] for name in chosen["kinds"][key] if name in kind})
    for kind in KINDS:
        chosen_kind = chosen["kinds"][kind.key]
        # A kind with no threshold in seconds never carries one; a learned
        # kind's seconds kept by an earlier release are let go, and it
        # starts at 0 % (rule NOTE-04).
        if kind.event_over is None:
            chosen_kind["event_over"] = None
        if kind.voice_over is None:
            chosen_kind["voice_over"] = None
        for side in ("event", "voice"):
            if not kind.learned:
                chosen_kind[f"{side}_percent"] = None
            elif not isinstance(chosen_kind[f"{side}_percent"], (int, float)):
                chosen_kind[f"{side}_percent"] = 0.0
    return chosen


def checked(asked: dict[str, Any]) -> dict[str, Any]:
    """The settings asked for, checked, over the defaults."""
    valid = SCHEMA(asked)
    return settings({CONF_ANNOUNCEMENTS: copy.deepcopy(valid)})


def only_announcements_changed(before: dict[str, Any], after: dict[str, Any]) -> bool:
    """Whether two sets of options differ in the announcements alone."""
    return {k: v for k, v in before.items() if k != CONF_ANNOUNCEMENTS} == {
        k: v for k, v in after.items() if k != CONF_ANNOUNCEMENTS
    }


def counts_sync(
    connection: Any, day: str, chosen: dict[str, Any], normals: dict[str, dict[str, Normal]] | None = None
) -> dict[str, dict[str, Any]]:
    """How often each kind would have fired on `day`, at the thresholds
    chosen, from the rows kept: an event's count and a voice's count,
    each out of the times judged (rule NOTE-03). A learned kind is
    counted against each one's alert floor from `normals`, and lists what
    stood out at the event's percentage (rule NOTE-04). A voice's count
    leaves out what fell in the quiet hours (rule NOTE-06)."""
    kinds = chosen["kinds"]
    normals = normals or {}
    found: dict[str, dict[str, Any]] = {}

    def heard(at: str) -> bool:
        """Whether a time outside the quiet hours, so it would be spoken."""
        try:
            local = dt_util.as_local(datetime.fromisoformat(at))
        except (TypeError, ValueError):
            return True
        return not quiet(local, chosen["quiet_from"], chosen["quiet_to"])

    def by_seconds(key: str, rows: list[tuple[str, float]]) -> dict[str, Any]:
        settings = kinds[key]
        counted: dict[str, Any] = {"of": len(rows)}
        for side in ("event", "voice"):
            over = settings[f"{side}_over"]
            counted[side] = None if over is None else sum(
                1 for at, seconds in rows if seconds >= over and (side == "event" or heard(at))
            )
        return counted

    stalls = [
        (at, seconds) for at, seconds, start_up in connection.execute(
            "SELECT ended_utc, seconds, during_start_up FROM stalls WHERE local_date = ? AND seen_by != 'workers'",
            (day,),
        )
        if not (start_up and chosen.get("suppress_restarts"))
    ]
    found["home_assistant_latency"] = by_seconds("home_assistant_latency", stalls)
    found["command_latency"] = by_seconds("command_latency", [
        (at, held / 1000) for at, held in connection.execute(
            "SELECT sent_utc, held_ms FROM commands WHERE local_date = ?", (day,)
        )
    ])
    for key, sql in (
        ("device_latency",
         "SELECT sent_utc, entity_id, device_ms / 1000.0 FROM answers WHERE local_date = ? AND device_ms > 0"),
        ("combined_latency",
         "SELECT sent_utc, entity_id, (home_ms + device_ms) / 1000.0 FROM answers"
         " WHERE local_date = ? AND device_ms > 0"),
        # A script another run called is told through that run (rule NOTE-05).
        ("automations_delayed",
         "SELECT started_utc, entity_id, own_seconds FROM automation_runs"
         " WHERE local_date = ? AND own_seconds > 0 AND called_by IS NULL"),
    ):
        found[key] = _learned_counts(connection.execute(sql, (day,)), normals.get(key, {}), kinds[key], heard)
    found["automations_delaying"] = by_seconds("automations_delaying", [
        (at, own_hold(_loads(held)) if delaying != "[]" else 0.0)
        for at, held, delaying in connection.execute(
            "SELECT started_utc, held, delaying FROM automation_runs WHERE local_date = ?", (day,)
        )
    ])
    changes = connection.execute(
        "SELECT at_utc, kind FROM events WHERE local_date = ? AND kind IN ('updates_slow', 'updates_usual_pace')", (day,)
    ).fetchall()
    # Back to the usual pace is an event, never said aloud (rule NOTE-08).
    found["slow_updates"] = {
        "event": len(changes), "voice": sum(1 for at, kind in changes if kind == "updates_slow" and heard(at)), "of": None,
    }
    return found


def _loads(text: Any) -> list[Any]:
    try:
        value = json.loads(text or "[]")
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def own_hold(held: list[Any]) -> float:
    """The longest stall a run's own step caused, from its held list
    (rule AUTO-11), or 0."""
    return max(
        (float(h.get("seconds") or 0.0) for h in held if isinstance(h, dict) and h.get("caused")),
        default=0.0,
    )


def _learned_counts(
    rows: Any, normals: dict[str, Normal], kind: dict[str, Any], heard: Callable[[str], bool]
) -> dict[str, Any]:
    """Counts against each one's own alert floor, out of the times judged,
    and the times that stood out at the event's percentage, longest
    first."""
    counts = {"event": 0, "voice": 0, "of": 0}
    stood_out: list[dict[str, Any]] = []
    for at, key, seconds in rows:
        normal = normals.get(key)
        if normal is None or seconds is None:
            continue
        counts["of"] += 1
        for side in ("event", "voice"):
            if seconds >= normal.alert_floor(kind[f"{side}_percent"] or 0.0) and (side == "event" or heard(at)):
                counts[side] += 1
        floor = normal.alert_floor(kind["event_percent"] or 0.0)
        if seconds >= floor:
            stood_out.append({"key": key, "seconds": round(seconds, 3), "alert_floor": round(floor, 3)})
    stood_out.sort(key=lambda item: -item["seconds"])
    found = normals_range(normals)
    return {
        **counts,
        "stood_out": stood_out[:STOOD_OUT_LISTED],
        "range": found,
        "with_normal": len(normals),
    }


def normals_range(normals: dict[str, Normal]) -> list[float] | None:
    """The shortest and longest of yesterday's times kept across them, or
    None when there was none (rule NOTE-04)."""
    ranges = [normal.yesterday for normal in normals.values() if normal.yesterday is not None]
    if not ranges:
        return None
    return [round(min(low for low, _high in ranges), 3), round(max(high for _low, high in ranges), 3)]

