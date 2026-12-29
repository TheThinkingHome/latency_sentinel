# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/figures.py, Version: 1.5.1 (2026-12-29)

"""The figures the dashboard shows, worked out in one place (rule
DASH-03).

The dashboard's commands only pass these on, and Device Sentinel will
ask for the same answers when it carries a Latency tab, so both always
agree. Anything read from the file is read in a worker thread, never on
the event loop.
"""

from __future__ import annotations

import bisect
import math
import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from awesomeversion import AwesomeVersion, AwesomeVersionException
from homeassistant.loader import IntegrationNotFound, async_get_integration
from homeassistant.util import dt as dt_util

from . import commands, device_states, events, floods, responses, updates
from .automations import AutomationRun, someone_waiting
from .commands import KeptCommand
from .responses import Answer, ResponseDay
from .cause import (
    EVENT_LOOP,
    FINISHED_WORK,
    LIBRARY_OWNER,
    MANY,
    OTHERS,
    OWNERS_NAMED,
    SEEN_BY_WORKERS,
    came_upon,
    why_of,
)
from .budget import HAPPENED_STARTED, BudgetStep
from .const import AUTOMATIONS_FULL, DOMAIN, OUTLINE_TIMED
from .database import StoredRunSpan, StoredStall
from .events import STARTED, Happening
from .outline import AUTOMATION as OUTLINE_AUTOMATION
from .outline import GARBAGE as OUTLINE_GARBAGE
from .outline import MORE as OUTLINE_MORE
from .outline import SCRIPT_STEP as OUTLINE_SCRIPT_STEP
from .outline import STATE as OUTLINE_STATE
from .outline import TEMPLATE as OUTLINE_TEMPLATE
from .outline import SHORTEST_KEPT_SECONDS
from .outline import UNSEEN as OUTLINE_UNSEEN
from .lines import lengths
from .recorder_watch import EVENT_KIND, INTEGRATION_STEP
from .watchdog import LOOK_SECONDS

if TYPE_CHECKING:
    from .loop_watch import LoopWatch

# The most stalls sent for one period, newest first; the figures count
# them all. 14 days of a house stalling every few seconds stays a page
# that opens at a press (rule DASH-09).
LISTED_AT_MOST = 20000

# Causes that are not an integration of their own, in the words the
# page shows (rule DASH-04).
NAMES_NOT_INTEGRATIONS = {
    "python": "Python, garbage collection",
    "homeassistant": "Home Assistant",
    "another_thread": "Code outside the event loop",
    "paused": "Home Assistant paused",
    "unknown": "Not known",
    EVENT_LOOP: "Python's own event loop",
    FINISHED_WORK: "Clearing up finished work",
    MANY: "Many sources",
}


_NAMES_KNOWN = f"{DOMAIN}_names_known"


async def async_names(hass: HomeAssistant, domains: set[str]) -> dict[str, str]:
    """Each cause's name as Home Assistant shows it: an integration's own
    name, or the words above. Each is looked up once a run and kept, so a
    Refresh reads no file; a domain that is no integration this run, one
    since removed, is kept by its domain and not looked for again."""
    known: dict[str, str] = hass.data.setdefault(_NAMES_KNOWN, dict(NAMES_NOT_INTEGRATIONS))
    for domain in domains - known.keys():
        if domain.startswith(LIBRARY_OWNER):
            # Work waiting from a library is named for the library
            # (rule LOOP-12).
            known[domain] = f"{domain.removeprefix(LIBRARY_OWNER)} library"
            continue
        try:
            known[domain] = (await async_get_integration(hass, domain)).name
        except (IntegrationNotFound, ValueError):
            known[domain] = domain
    return {domain: known[domain] for domain in domains}


def stall_kind(integration: str | None) -> str:
    """The kind a stall's cause is, for the dashboard's Kind chip (rule
    DASH-06)."""
    if integration is None or integration == "unknown":
        return "unknown"
    if integration in ("python", "homeassistant", "another_thread", "paused", MANY):
        return integration
    return "integration"


def shown_library(stall: StoredStall) -> str | None:
    """The library a stall's row names, if any. Garbage collection's name
    already says it, so a library kept with one is not shown (rule
    CAUSE-07)."""
    return None if stall.integration == "python" else stall.library


def _is_number(detail: str) -> bool:
    """Whether a detail is a number, as a slow set-up's is."""
    return detail.replace(".", "", 1).isdigit()


def _told(happening: Happening, names: dict[str, str], steps: dict[int, str], slow: list[Happening]) -> str:
    """One happening in the words the dashboard shows; a start with the
    slowest set-ups it had, one whose time is no number left out."""
    # The recorder's subject is what held the database, not an
    # integration to name (rule LOOP-14).
    subject = happening.subject if happening.kind == events.RECORDER_BEHIND else names.get(happening.subject, happening.subject)
    if happening.kind == events.RECORDER_BEHIND:
        return _recorder_words(subject, happening.detail, names)
    if happening.kind == commands.HELD:
        return _command_words(subject, happening.detail, names, steps.get(id(happening), ""))
    if happening.kind in floods.KINDS:
        return _flood_words(happening.kind, subject, happening.detail, names)
    if happening.kind == responses.RESPONSE:
        return _response_words(happening.detail, names)
    if happening.kind in (device_states.UPSTREAM_DOWN, device_states.UPSTREAM_RESTORED):
        return _upstream_words(happening.kind, happening.subject, happening.detail)
    words = _event_words(happening.kind, subject, happening.detail)
    if happening.kind == events.STARTED and slow:
        ranked = slowest_first(slow)
        named = ", ".join(f"{names.get(h.subject, h.subject)} {h.detail} s" for h in ranked[:SLOWEST_NAMED])
        more = len(ranked) - SLOWEST_NAMED
        words += (f". Slowest to set up: {named}" if named else "") + (f", and {more} more" if more > 0 else "")
    return words


def slowest_first(slow: list[Happening]) -> list[Happening]:
    """The integrations slow to set up, slowest first; one whose time is
    no number is left out."""
    return sorted((h for h in slow if _is_number(h.detail)), key=lambda h: -float(h.detail))


def _event_words(kind: str, name: str, detail: str) -> str:
    """What happened, in the words the dashboard shows (rule EVT-02)."""
    if kind == events.STARTED:
        return "Home Assistant started"
    if kind == events.STOPPING:
        return "Home Assistant stopping"
    if kind == events.RESTART_ASKED:
        return "Restart asked for" if detail == "restart" else "Stop asked for"
    if kind == events.SLOW_SET_UP:
        return f"{name} took {detail} s to set up"
    if kind == events.LOADED:
        return f"{name} loaded"
    if kind == events.UNLOADED:
        return f"{name} unloaded"
    if kind == events.FAILED:
        if detail == "setup_retry":
            return f"{name} failed to load, retrying"
        if detail == "failed_unload":
            return f"{name} failed to unload"
        return f"{name} failed to load"
    if kind == events.RELOADED:
        if detail == "reload_core_config":
            return "Core configuration reloaded"
        if detail == "reload_all":
            return "All YAML configuration reloaded"
        if detail == "reload":
            return f"{name} reloaded"
        return f"{name} reloaded ({detail.removeprefix('reload_').replace('_', ' ')})"
    if kind == events.UPDATED:
        return f"{name} updated, {detail}"
    if kind == events.ROLLED_BACK:
        return f"{name} rolled back, {detail}"
    if kind == events.INSTALLED:
        return f"{name} installed, version {detail}" if detail else f"{name} installed"
    if kind == events.REMOVED:
        return f"{name} removed"
    if kind == events.MONITORING_ON:
        return "Monitoring turned on"
    if kind == events.MONITORING_OFF:
        return "Monitoring turned off"
    if kind == events.BACKUP_STARTED:
        return "Backup started"
    if kind == events.BACKUP_FINISHED:
        return "Backup finished"
    if kind == events.RECORDER_BEHIND:
        return _recorder_words(name, detail)
    if kind in updates.KINDS:
        return _update_words(kind, name, detail)
    if kind == commands.HELD:
        return _command_words(name, detail)
    if kind in floods.KINDS:
        return _flood_words(kind, name, detail)
    if kind == responses.RESPONSE:
        return _response_words(detail)
    if kind == events.RECORDER_STOPPED:
        return "The recorder stopped recording: history is not saved until Home Assistant restarts"
    return kind


def fmt_length(seconds: float) -> str:
    """A length as the stalls show it: two decimals under 10 s, one under
    a minute, then minutes and seconds (rule DASH-05)."""
    if seconds < 10:
        return f"{seconds:.2f} s"
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} min {rest} s" if rest else f"{minutes} min"


def fmt_part(seconds: float) -> str:
    """A part of a command's time, in the dashboard's words: one that
    rounds to nothing is "under 0.01 s" (rule DASH-05)."""
    return "under 0.01 s" if seconds < 0.005 else fmt_length(seconds)


# What the recorder was doing, in words, by the key kept (rule LOOP-14).
RECORDER_STEPS: dict[str, str] = {
    "saving": "saving to the database",
    "preparing": "preparing changes to save",
    "statistics": "working out long-term statistics",
    "purging": "purging old history",
    "cleanup": "tidying the database",
    "checking": "checking its connection to the database",
    "connecting": "connecting to the database",
    "starting": "waiting for Home Assistant to finish starting",
    "upgrade": "upgrading the database",
    "backup": "held for a backup",
}


def _recorder_words(cause: str, detail: str, names: dict[str, str] | None = None) -> str:
    """How far behind the recorder fell, for how long, and what held the
    database or what the recorder was doing, if known (rule LOOP-14).
    Kept to the millisecond as "behind|lasted|most waiting|step", then
    what filled the recorder's line, how many writes it made and of how
    many, when one thing made most; an older line has fewer parts."""
    parts = detail.split("|")
    try:
        behind_ms, lasted_ms, peak = (int(part) for part in parts[:3])
    except ValueError:
        return "History fell behind"
    step = parts[3] if len(parts) > 3 else ""
    words = (
        f"History {fmt_length(behind_ms / 1000)} behind for {fmt_length(lasted_ms / 1000)}, "
        f"{peak:,} {'write' if peak == 1 else 'writes'} waiting"
    )
    if cause == "backup":
        return words + ", while a backup held the database"
    if cause == "upgrade":
        return words + ", while the database was being upgraded"
    if step.startswith(INTEGRATION_STEP):
        domain = step.removeprefix(INTEGRATION_STEP)
        words += f", while the recorder was running work for {(names or {}).get(domain, domain)}"
    elif doing := RECORDER_STEPS.get(step):
        words += f", while the recorder was {doing}"
    filled = _filled_by(parts[4:7], names)
    return f"{words}; {filled}" if filled else words


def _filled_by(parts: list[str], names: dict[str, str] | None) -> str:
    """What filled the recorder's line: "16,900 of 17,400 changes came
    from cover.porch" (rule LOOP-14)."""
    if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
        return ""
    who, made, total = parts[0], int(parts[1]), int(parts[2])
    if who.startswith(EVENT_KIND):
        return f"{made:,} of {total:,} changes were {who.removeprefix(EVENT_KIND)} events"
    if who.startswith(INTEGRATION_STEP):
        domain = who.removeprefix(INTEGRATION_STEP)
        who = (names or {}).get(domain, domain)
    return f"{made:,} of {total:,} changes came from {who}"



def _whole(seconds: float) -> str:
    """An interval or a long span in whole units: "30 s", "5 min",
    "23 h 50 min"."""
    seconds = round(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    if minutes:
        return f"{minutes} min {secs} s" if secs else f"{minutes} min"
    return f"{secs} s"


def _update_words(kind: str, name: str, detail: str) -> str:
    """An integration's updates failing or slow, and well again, in words
    (rule LOOP-15). A polled entity is named; a fetcher is the
    integration's own."""
    parts = detail.split("|")
    entity = parts[0] if parts else ""
    try:
        if kind == updates.FAILING:
            timed_out = parts[1] == updates.TIMED_OUT
            if entity:
                return f"{name} {'timed out updating' if timed_out else 'could not update'} {entity}"
            return f"{name} {'timed out fetching' if timed_out else 'could not fetch'} its data"
        if kind == updates.WORKING:
            failures, lasted_ms = int(parts[1]), int(parts[2])
            what = f"updating {entity}" if entity else "fetching its data"
            plural = "failure" if failures == 1 else "failures"
            return f"{name} {what} again, after {failures:,} {plural} over {_whole(lasted_ms / 1000)}"
        if kind == updates.SLOW:
            took = int(parts[1]) / 1000
            what = f"to update {entity}" if entity else "to fetch its data"
            words = f"{name} took {fmt_length(took)} {what}"
            if parts[2] and took > int(parts[2]) / 1000:
                words += f", longer than its {_whole(int(parts[2]) / 1000)} interval"
            if parts[3]:
                words += f" (usual {fmt_length(int(parts[3]) / 1000)})"
            return words
        if kind == updates.USUAL_PACE:
            count, longest_ms = int(parts[1]), int(parts[2])
            what = f"updating {entity}" if entity else "fetching its data"
            plural = "slow update" if count == 1 else "slow updates"
            return f"{name} {what} at its usual pace again, after {count:,} {plural}, the longest {fmt_length(longest_ms / 1000)}"
    except (IndexError, ValueError):
        pass
    return f"{name} updates"


# Who sent a command, when no automation, script or integration did (rule
# LOOP-19).
SENDERS = {commands.PERSON: "a person", commands.APP: "an app"}


def _sender_words(who: str, names: dict[str, str] | None) -> str:
    """Who sent a command, in its line: an integration by its name (rule
    LOOP-19), an automation or script by its own."""
    if not who:
        return ""
    return f" from {_who_words(who, names)}"


def _who_words(who: str, names: dict[str, str] | None) -> str:
    """Who sent a command: a person, an app, or a name."""
    return SENDERS.get(who) or (names or {}).get(who, who)


def sending_integration(detail: str) -> str | None:
    """The integration that sent a command, from its line's detail."""
    parts = detail.split("|")
    who = parts[2] if len(parts) > 2 else ""
    return who if who and "." not in who and who not in commands.NOT_LOOKED_UP else None


def _command_words(name: str, detail: str, names: dict[str, str] | None = None, step: str = "") -> str:
    """A command Home Assistant held, in words (rule LOOP-16): who sent
    it, its time in Home Assistant, its wait for the integration, and how
    much of that wait a stall can have held. Kept to the millisecond as
    "entity|device|who|total|turn|running|held|stall|waiting|update|failed",
    then what the stall was working on, why, and what set off the run
    that sent it (rules CAUSE-09, CAUSE-10, AUTO-11). Said as felt when
    someone may have been waiting on it (rule LOOP-18)."""
    parts = detail.split("|")
    try:
        entity, _device, who = parts[0], parts[1], parts[2]
        total, turn, running, held = (int(part) / 1000 for part in parts[3:7])
        stall, waiting = parts[7], int(parts[8]) / 1000
        update_running, failed = parts[9] == "1", parts[10] == "1"
    except (IndexError, ValueError):
        return f"A command to {name} held"
    words = f"Command to {entity}{_sender_words(who, names)}"
    # The step of the run that sent it, once the run is read (rule
    # LOOP-19).
    if step and who and who not in commands.NOT_LOOKED_UP:
        words += f" at {step}"
    words += f" {'failed after' if failed else 'took'} {fmt_length(total)}: {fmt_part(turn + running)} in Home Assistant"
    if turn * 1000 >= commands.TURN_NAMED_MS:
        words += f" ({fmt_length(turn)} waiting its turn)"
    if waiting * 1000 >= commands.WAITING_NAMED_MS:
        words += f", {fmt_length(waiting)} waiting for {name}"
    working, why, source = (parts[11:14] + ["", "", ""])[:3]
    if held > 0:
        words += f", up to {fmt_length(held)} of it held by {(names or {}).get(stall, stall)}"
        if working:
            words += f" (on {(names or {}).get(working, working.partition(':')[2])})"
        if why:
            words += f", {why}"
    if update_running:
        words += ", sent while its update was running"
    felt = felt_of(total) if _waited_on(entity, who, source) else None
    if felt and held > 0:
        words += f"; {felt}"
    return words


# How long a wait a person feels, and the words for it (rule LOOP-18):
# from a quarter of a second at a switch or a button, from a second
# everywhere. Under a quarter of a second it is not felt on its own.
FELT_AT_A_SWITCH = "felt at a switch"
FELT_EVERYWHERE = "felt everywhere"
FELT_FROM_SECONDS = 0.25
FELT_EVERYWHERE_SECONDS = 1.0


def _waited_on(entity_id: str, who: str, source: str) -> bool:
    """Whether someone may have been waiting on a command: one a person
    sent, or a run a person or a device's change set off. Not an update
    being installed, which takes minutes and nobody stands at (rule
    LOOP-18)."""
    return not entity_id.startswith("update.") and (who == commands.PERSON or someone_waiting(source))


def felt_of(seconds: float) -> str | None:
    """The words for a wait someone was there for, or None when it is too
    short to feel (rule LOOP-18)."""
    if seconds >= FELT_EVERYWHERE_SECONDS:
        return FELT_EVERYWHERE
    if seconds >= FELT_FROM_SECONDS:
        return FELT_AT_A_SWITCH
    return None


def run_felt(source: str, held: list[dict[str, Any]]) -> tuple[float, str | None]:
    """How long stalls held a run, and the words when someone may have
    been waiting on it: one set off by a person or a device (rules AUTO-11,
    LOOP-18)."""
    seconds = round(sum(float(entry.get("seconds") or 0.0) for entry in held), 3)
    return seconds, felt_of(seconds) if someone_waiting(source) else None


def _flood_words(kind: str, name: str, detail: str, names: dict[str, str] | None = None) -> str:
    """One entity sent command after command, in words (rule LOOP-21).
    Kept as "entity|device|who sent most|how many of them|commands|over
    how many milliseconds|most in a minute"."""
    parts = detail.split("|")
    try:
        entity, _device, who = parts[0], parts[1], parts[2]
        sent, count, lasted_ms, most = (int(part) for part in parts[3:7])
    except (IndexError, ValueError):
        return f"Too many commands to {name}"
    sender = _who_words(who, names) if who else ""
    by = "" if not sender else f", all from {sender}" if sent == count else f", most of them from {sender}"
    over = fmt_length(lasted_ms / 1000)
    if kind == floods.FLOOD:
        return f"Command to {entity} sent again and again: {count:,} in {over}{by}"
    return f"Command to {entity} no longer sent again and again: {count:,} in {over}, up to {most:,} in a minute{by}"


def command_links(detail: str, words: str) -> list[dict[str, str]]:
    """The words of a command's line that open another view (rule
    DASH-25): its entity, the Devices view at its device; the automation
    or script that sent it, the Automations view at it. Each only when it
    is in the words. A flood's line is kept in the same order (rule
    LOOP-21)."""
    parts = detail.split("|")
    if len(parts) < 3:
        return []
    entity, device, who = parts[0], parts[1], parts[2]
    links = []
    if entity and f"Command to {entity}" in words:
        links.append({"words": entity, "view": "devices", "device": device or entity})
    if who.split(".")[0] in ("automation", "script") and f" from {who}" in words:
        links.append({"words": who, "view": "automations", "find": who})
    return links


def _response_words(detail: str, names: dict[str, str] | None = None) -> str:
    """A device's answer to a command, as Device Sentinel measured it,
    with Home Assistant's own part taken out (rule LOOP-17). Kept as
    "entity|device|who|outcome|home|device|usual|waited|stall|set|upstream|
    service|late" in milliseconds. An answer more than 5 s after the command
    cannot carry its context, so it may have been someone at the switch."""
    parts = detail.split("|")
    try:
        entity, _device, who, outcome = parts[0], parts[1], parts[2], parts[3]
        home = int(parts[4]) / 1000
        device = int(parts[5]) / 1000 if parts[5] else None
        usual = int(parts[6]) / 1000 if parts[6] else None
        waited = int(parts[7]) / 1000 if parts[7] else None
        stall, upstream = parts[8], parts[10]
        service = parts[11] if len(parts) > 11 else ""
        late = len(parts) > 12 and parts[12] == "1"
    except (IndexError, ValueError):
        return "A device's answer to a command (Device Sentinel)"
    words = f"Command to {entity}{_sender_words(who, names)}"
    words += f": {fmt_part(home)} in Home Assistant, "
    if outcome == responses.NO_RESPONSE:
        words += "no answer from the device" + (f" after {fmt_length(waited)}" if waited is not None else "")
    elif outcome == responses.FAILED:
        words += "the device reported it failed"
    elif late:
        seen = "on" if service.endswith("turn_on") else "off" if service.endswith("turn_off") else "to change"
        words += f"seen {seen} after {fmt_length(device or 0.0)}"
    else:
        words += f"{fmt_part(device or 0.0)} for the device to answer"
    if usual is not None and outcome not in (responses.NO_RESPONSE, responses.FAILED):
        words += f" (usually {fmt_length(usual)})"
    if late and outcome not in (responses.NO_RESPONSE, responses.FAILED):
        words += "; may include a press on the switch"
    if upstream:
        words += f", while {(names or {}).get(upstream, upstream)} was down"
    if stall:
        words += f"; Home Assistant was held by {(names or {}).get(stall, stall)} meanwhile, so it may read late"
    return words + " (Device Sentinel)"


# The groups each kind of happening is shown in, by the colour of its
# line and the key above the list (rule DASH-19).
GROUPS: dict[str, str] = {
    events.STARTED: "home_assistant",
    events.STOPPING: "home_assistant",
    events.RESTART_ASKED: "home_assistant",
    events.MONITORING_ON: "home_assistant",
    events.MONITORING_OFF: "home_assistant",
    events.SLOW_SET_UP: "integrations",
    events.LOADED: "integrations",
    events.UNLOADED: "integrations",
    events.RELOADED: "integrations",
    events.UPDATED: "integrations",
    events.ROLLED_BACK: "integrations",
    events.INSTALLED: "integrations",
    events.REMOVED: "integrations",
    events.FAILED: "problems",
    events.RECORDER_STOPPED: "problems",
    events.BACKUP_STARTED: "backups",
    events.BACKUP_FINISHED: "backups",
    events.RECORDER_BEHIND: "database",
    updates.FAILING: "updates",
    updates.WORKING: "updates",
    updates.SLOW: "updates",
    updates.USUAL_PACE: "updates",
    commands.HELD: "commands",
    responses.RESPONSE: "commands",
    floods.FLOOD: "problems",
    floods.FLOOD_OVER: "problems",
    device_states.UPSTREAM_DOWN: "problems",
    device_states.UPSTREAM_RESTORED: "problems",
}


def _upstream_words(kind: str, name: str, detail: str) -> str:
    """An outage Device Sentinel announced, or its end, in words (rule
    LOOP-20): "Zigbee2MQTT bridge down, 12 devices (Device Sentinel)"."""
    parts = (detail.split("|") + ["", "", ""])[:3]
    count = f", {parts[1]} device{'s' if parts[1] != '1' else ''}" if parts[1] else ""
    if kind == device_states.UPSTREAM_DOWN:
        return f"{name} down{count} (Device Sentinel)"
    lasted = f" after {fmt_length(int(parts[2]))}" if parts[2].isdigit() else ""
    return f"{name} back{lasted}{count} (Device Sentinel)"


def _held_by(detail: str) -> str:
    """The integration whose stall held a command, from its kept line."""
    parts = detail.split("|")
    return parts[7] if len(parts) > 7 else ""


def group_of(kind: str, subject: str) -> str:
    """The group a happening is shown in: Home Assistant's own update is
    Home Assistant's (rule DASH-19)."""
    if kind in (events.UPDATED, events.ROLLED_BACK) and subject == "homeassistant":
        return "home_assistant"
    return GROUPS.get(kind, "home_assistant")


# Names that say nothing of the job, passed over for the next line in.
# A stall in these is told by the runs it fell in, "during …"; their own
# code's names only say a run or a check was handled (rule DASH-06).
RUNS_NAMED = frozenset({"automation", "script"})
# Files of wrappers around the real work, passed over for the line inside.
WRAPPER_FILES = ("/decorators.py",)
SAYS_NOTHING = frozenset({"<lambda>", "<module>", "<genexpr>", "<listcomp>", "__call__", "__init__",
                          "wrapper", "_wrapper", "run", "_run", "inner", "_inner", "func", "callback"})


def doing_of(domain: str, where: list[str]) -> str:
    """What an integration was doing in a stall, in words: the function of
    its own line nearest the event loop among those kept, its name read
    as words, "async_" and underscores left out (rule DASH-06). Empty when
    none of its own lines is kept or the name says nothing, and for
    automations and scripts."""
    if domain in RUNS_NAMED:
        return ""
    marks = (f"custom_components/{domain}/", f"homeassistant/components/{domain}/")
    for line in reversed(where):
        path, _, function = line.partition(" in ")
        if not path.startswith(marks) or function in SAYS_NOTHING or path.rpartition(":")[0].endswith(WRAPPER_FILES):
            continue
        name = function.strip("_")
        for prefix in ("async_", "_async_"):
            name = name.removeprefix(prefix)
        name = name.strip("_").replace("_", " ").strip()
        if name:
            return name
    return ""


class _RunIndex:
    """The runs a stall touched, found by its integration: each stall is
    held only against the runs that recorded its integration (rules
    AUTO-08, DASH-06)."""

    def __init__(self, runs: list[StoredRunSpan]) -> None:
        self._by_integration: dict[str, list[tuple[float, float, str, str]]] = {}
        for run in runs:
            began = datetime.fromisoformat(run.began_utc).timestamp()
            ended = datetime.fromisoformat(run.ended_utc).timestamp()
            for integration in set(run.integrations):
                self._by_integration.setdefault(integration, []).append((began, ended, run.name, run.entity_id))

    def during(self, integration: str, ended: float, seconds: float) -> list[tuple[str, str]]:
        """Each run's name and its automation or script, once each."""
        began = ended - seconds
        found: list[tuple[str, str]] = []
        for run_began, run_ended, name, entity_id in self._by_integration.get(integration, ()):
            if began <= run_ended and ended >= run_began and name not in (n for n, _ in found):
                found.append((name, entity_id))
        return found


# Things of one kind to one integration this close together are told
# as one line with a count (rule EVT-04).
SAME_MOMENT_SECONDS = 1.0

# The periods the dashboard offers (rule DASH-09), each from a start to
# now, but yesterday and an earlier day, which end at midnight.
PERIODS = ("today", "last_24_hours", "yesterday", "last_7_days", "last_14_days", "day")
# The days a person can step back through: today and the 13 before it,
# the 14 days kept (rule DASH-14).
DAYS_KEPT = 14


class DayNotKept(ValueError):
    """A day asked for that is not among the days kept."""


def kept_day(day: str | None, now: datetime) -> date:
    """The local day asked for, checked against the days kept; none
    asked for is today (rule DASH-14)."""
    today = dt_util.as_local(now).date()
    if day is None:
        return today
    try:
        wanted = date.fromisoformat(day)
    except ValueError as err:
        raise DayNotKept(day) from err
    if not today - timedelta(days=DAYS_KEPT - 1) <= wanted <= today:
        raise DayNotKept(day)
    return wanted


def period_window(period: str, now: datetime, day: date | None = None) -> tuple[datetime, datetime]:
    """A period's start and end in UTC: whole local days from midnight,
    or the last 24 hours to the moment (rule DASH-09). A day runs from
    its midnight to the next, or to now when it is today (rule DASH-14)."""
    local = dt_util.as_local(now)
    midnight = dt_util.start_of_local_day(local)
    if period == "day" and day is not None:
        start = dt_util.start_of_local_day(day)
        if day >= local.date():
            return dt_util.as_utc(start), now
        end = dt_util.start_of_local_day(day + timedelta(days=1))
        return dt_util.as_utc(start), dt_util.as_utc(end)
    if period == "last_24_hours":
        return now - timedelta(hours=24), now
    if period == "yesterday":
        return dt_util.as_utc(dt_util.start_of_local_day(midnight - timedelta(hours=12))), dt_util.as_utc(midnight)
    days_back = {"last_7_days": 6, "last_14_days": 13}.get(period, 0)
    first = dt_util.start_of_local_day((midnight - timedelta(days=days_back)).date())
    return dt_util.as_utc(first), now


def _steps(period: str, day: date | None, now: datetime) -> dict[str, Any]:
    """The day shown and the days Back and Forward go to, for a period
    of one day. A span of days runs to now, so there is nothing after
    it; Back goes to yesterday, one day at a time from there (rule
    DASH-14)."""
    today = dt_util.as_local(now).date()
    shown = {"today": today, "yesterday": today - timedelta(days=1), "day": day}.get(period)
    if shown is None:
        return {"day": None, "back": (today - timedelta(days=1)).isoformat(), "forward": None, "is_today": False}
    first = today - timedelta(days=DAYS_KEPT - 1)
    back = shown - timedelta(days=1)
    forward = shown + timedelta(days=1)
    return {
        "day": shown.isoformat(),
        "back": back.isoformat() if back >= first else None,
        "forward": forward.isoformat() if forward <= today else None,
        "is_today": shown == today,
    }


async def async_period(
    hass: HomeAssistant, watch: LoopWatch, period: str = "today", day: str | None = None
) -> dict[str, Any]:
    """A period at a glance, every stall in it, newest first, and what
    happened in Home Assistant (rules DASH-03, DASH-06, DASH-09). Read
    from the file in a worker thread (rule DASH-02).

    Every stall is sent, up to a safety limit, so the page's counts are
    true to the whole period; each is a short row of numbers pointing
    into the lists of names sent once beside them, which keeps 14 days
    of a busy house small enough to send at a press."""
    period, wanted, since, until, now = _window(period, day)
    record = await watch.async_period_record(since, until)
    domains = {stall.integration or "unknown" for stall in record.stalls}
    # Whose code a garbage collection came upon (rule CAUSE-08).
    domains |= {
        running for stall in record.stalls
        if stall.integration == "python" and (running := came_upon(stall.where_lines()))
    }
    names = await async_names(hass, domains | happening_domains(record.happenings))
    names.setdefault("homeassistant", "Home Assistant")
    held_steps = await _held_steps(watch, record.happenings)
    name_worked_on(hass, record.happenings, names)
    budget = watch.budget
    used = budget.used_percent
    # Building the rows takes the longest, so it is done in a worker
    # thread, on data no one else holds (rule DASH-02).
    built = await hass.async_add_executor_job(
        _build_rows, record.stalls, record.runs, names, backup_windows(record.happenings)
    )
    _add_links(hass, built)
    steps = _with_starts(await watch.async_period_steps(since, until), record.happenings)
    return {
        "period": period,
        **_steps(period, wanted, now),
        "since": since.isoformat(),
        "until": until.isoformat(),
        "monitoring": watch.monitoring,
        **built["figures"],
        "own_seconds_per_hour": (
            round(watch.processor_seconds_per_hour, 2) if watch.processor_seconds_per_hour is not None else None
        ),
        "budget_seconds_per_hour": budget.seconds_per_hour_allowed,
        "budget_used_percent": round(used, 1) if used is not None else None,
        # Runs are kept only while automation timing is on, so a period
        # it was paused in undercounts the stalls during an automation.
        "automation_timing_paused": record.timing_paused,
        "listed_at_most": LISTED_AT_MOST,
        # Each row: when it ended (milliseconds since 1970, UTC), its
        # length in seconds, 1 if while starting, its cause and library
        # by place in the lists below (-1 for none), and the automations
        # it fell in.
        "rows": built["rows"],
        # Each cause's stalls and time held up, largest first (rule DASH-13).
        "by_cause": built["by_cause"],
        "causes": built["causes"],
        "libraries": built["libraries"],
        "doings": built["doings"],
        # What each stall was working on, by the name Home Assistant
        # shows (rule CAUSE-09).
        "working_on": [working_on_name(hass, subject) for subject in built["working_on"]],
        "whys": built["whys"],
        "came_upon": built["came_upon"],
        "automations": built["automations"],
        "automation_links": built["automation_links"],
        "events": _events_in_words(record.happenings, names, held_steps),
        # What someone may have waited on that a stall held: commands and
        # runs set off by a person or a device (rule LOOP-18).
        "felt": _felt(record.happenings, record.runs, record.stalls),
        # The budget's steps in the period, oldest first (rule DASH-18).
        "budget_steps": [step.as_dict() for step in steps],
    }


def happening_domains(happenings: list[Happening]) -> set[str]:
    """Every integration the lines name, so each can be named as Home
    Assistant shows it."""
    domains = {h.subject for h in happenings if h.subject and h.subject != "homeassistant"}
    # The integration whose stall held a command (rule LOOP-16).
    domains |= {held for h in happenings if h.kind == commands.HELD and (held := _held_by(h.detail))}
    # The integration that sent one (rule LOOP-19).
    domains |= {
        sender for h in happenings
        if h.kind in (commands.HELD, responses.RESPONSE, *floods.KINDS) and (sender := sending_integration(h.detail))
    }
    # The integration whose work or whose entities filled the recorder's
    # line (rule LOOP-14).
    domains |= {
        part.removeprefix(INTEGRATION_STEP) for h in happenings if h.kind == events.RECORDER_BEHIND
        for part in h.detail.split("|") if part.startswith(INTEGRATION_STEP)
    }
    return domains


def name_worked_on(hass: HomeAssistant, happenings: list[Happening], names: dict[str, str]) -> None:
    """Add what a stall that held a command was working on, by its name
    (rule CAUSE-09)."""
    for happening in happenings:
        parts = happening.detail.split("|") if happening.kind == commands.HELD else []
        if len(parts) > 11 and parts[11]:
            names[parts[11]] = working_on_name(hass, parts[11])["name"]


async def _held_steps(watch: LoopWatch, happenings: list[Happening]) -> dict[int, str]:
    """The step that sent each held command an automation or script sent,
    from the commands kept, by the happening it is told in (rule
    LOOP-19)."""
    wanted: list[tuple[int, str, str, datetime]] = []
    for happening in happenings:
        if happening.kind != commands.HELD:
            continue
        parts = happening.detail.split("|")
        if len(parts) < 4 or not parts[2].startswith(("automation.", "script.")) or not parts[3].isdigit():
            continue
        wanted.append((id(happening), parts[0], parts[2], happening.at - timedelta(milliseconds=int(parts[3]))))
    if not wanted:
        return {}
    found: dict[int, str] = {}
    later: list[tuple[int, str, str, datetime]] = []
    for key, entity_id, who, sent in wanted:
        step = next(
            (
                c.step for c in reversed(watch.commands.unwritten)
                if c.step and c.entity_id == entity_id and c.who == who
                and abs((datetime.fromisoformat(c.sent_utc) - sent).total_seconds()) <= SAME_COMMAND_SECONDS
            ),
            "",
        )
        if step:
            found[key] = step
        else:
            later.append((key, entity_id, who, sent))
    if later and watch.database is not None and watch.database.is_open:
        apart = timedelta(seconds=SAME_COMMAND_SECONDS)
        steps = await watch.database.async_command_steps(
            [(e, w, dt_util.as_utc(s - apart).isoformat(), dt_util.as_utc(s + apart).isoformat()) for _k, e, w, s in later]
        )
        found.update({key: step for (key, *_rest), step in zip(later, steps, strict=True) if step})
    return found


def command_felt(detail: str) -> tuple[str | None, float]:
    """Whether someone may have felt a held command, and how long it took
    in all (rule LOOP-18)."""
    parts = detail.split("|")
    try:
        total, held = int(parts[3]) / 1000, int(parts[6]) / 1000
    except (IndexError, ValueError):
        return None, 0.0
    source = parts[13] if len(parts) > 13 else ""
    felt = felt_of(total) if held > 0 and _waited_on(parts[0], parts[2], source) else None
    return felt, total


def _felt(
    happenings: list[Happening], runs: list[StoredRunSpan], stalls: list[StoredStall] | None = None
) -> dict[str, Any]:
    """How many commands and runs someone may have waited on were held
    long enough to feel, at a switch and everywhere (rule LOOP-18); each
    such run, and the stalls that held any of them, so the figure can
    list them (rule DASH-26)."""
    found = {FELT_AT_A_SWITCH: 0, FELT_EVERYWHERE: 0}
    # Each felt command's or run's span, and the causes that held it.
    spans: list[tuple[float, float, set[str]]] = []
    felt_runs: list[dict[str, Any]] = []
    for happening in happenings:
        if happening.kind != commands.HELD:
            continue
        felt, total = command_felt(happening.detail)
        if felt:
            found[felt] += 1
            ended = happening.at.timestamp()
            parts = happening.detail.split("|")
            spans.append((ended - total, ended, {parts[7]} if len(parts) > 7 and parts[7] else set()))
    for run in runs:
        seconds, felt = run_felt(run.source, run.held)
        if felt:
            found[felt] += 1
            began = datetime.fromisoformat(run.began_utc).timestamp()
            ended = datetime.fromisoformat(run.ended_utc).timestamp()
            spans.append((began, ended, {str(entry.get("by")) for entry in run.held if entry.get("by")}))
            felt_runs.append({
                "at": run.began_utc, "name": run.name, "entity_id": run.entity_id,
                "held_seconds": seconds, "felt": felt,
            })
    held_them = []
    for stall in stalls or []:
        ended = datetime.fromisoformat(stall.ended_utc).timestamp()
        cause = stall.integration or "unknown"
        if any(began <= ended and ended - stall.seconds <= until and (not by or cause in by) for began, until, by in spans):
            held_them.append(round(ended * 1000))
    return {
        "at_a_switch": found[FELT_AT_A_SWITCH], "everywhere": found[FELT_EVERYWHERE],
        "stalls": held_them, "runs": felt_runs,
    }


def _with_starts(steps: list[BudgetStep], happenings: list[Happening]) -> list[BudgetStep]:
    """The budget's steps, with each restart that put the detection back
    at full detail where no step said so (rules BUD-06, DASH-18): steps
    recorded before a restart was recorded as a step of its own."""
    starts = [h.at for h in happenings if h.kind == STARTED]
    if not steps or not starts:
        return steps
    shown: list[BudgetStep] = []
    for i, step in enumerate(steps):
        shown.append(step)
        if step.level == 0:
            continue
        upto = steps[i + 1].at if i + 1 < len(steps) else None
        after = [at for at in starts if at > step.at and (upto is None or at < upto)]
        if after:
            shown.append(BudgetStep(after[0], HAPPENED_STARTED, 0, LOOK_SECONDS, AUTOMATIONS_FULL, 0.0, 0.0))
    return shown


def _window(period: str, day: str | None) -> tuple[str, date | None, datetime, datetime, datetime]:
    """A period's name, its day if one, and its start, end and now."""
    now = dt_util.utcnow()
    wanted = kept_day(day, now) if period == "day" else None
    if wanted is not None and wanted == dt_util.as_local(now).date():
        period = "today"
    since, until = period_window(period, now, wanted)
    return period, wanted, since, until, now


# The held-up and holding runs a reply lists at most, newest first.
RUNS_LISTED_AT_MOST = 500


async def async_automations(
    hass: HomeAssistant, watch: LoopWatch, period: str = "today", day: str | None = None
) -> dict[str, Any]:
    """Each automation and script in a period, with its runs, how many a
    stall held up or that held others up, its usual time and its slowest;
    then those held-up and holding runs, newest first, each in stages with
    its three slowest steps (rule DASH-17); a queued run that waited for
    its own previous run is listed with them (rule AUTO-12). Read in a
    worker thread."""
    period, wanted, since, until, now = _window(period, day)
    built = await watch.async_with_period_runs(since, until, _build_automations)
    # The integrations named in the runs listed, by the names Home
    # Assistant shows; a few, looked up once a run.
    names = await async_names(hass, {
        d for run in built["runs"] for d in (*run["delayed_by"], *run["delaying"], *(e.get("by") for e in run["held"]))
        if isinstance(d, str)
    })
    for run in built["runs"]:
        run["delayed_by"] = [names.get(d, d) for d in run["delayed_by"]]
        run["delaying"] = [names.get(d, d) for d in run["delaying"]]
        # Each stall that held it, by the names Home Assistant shows
        # (rules AUTO-11, CAUSE-09).
        for entry in run["held"]:
            entry["by"] = names.get(entry.get("by") or "", entry.get("by") or "")
            subject = entry.get("working_on")
            entry["working_on"] = working_on_name(hass, subject)["name"] if isinstance(subject, str) and subject else None
    registry = er.async_get(hass)
    for entry in built["automations"]:
        found = registry.async_get(entry["entity_id"]) if entry["entity_id"].startswith("automation.") else None
        entry["link"] = f"/config/automation/trace/{found.unique_id}" if found and found.unique_id else None
    links = {entry["entity_id"]: entry["link"] for entry in built["automations"]}
    for run in built["runs"]:
        run["link"] = links.get(run.pop("entity_id"))
    return {
        "period": period,
        **_steps(period, wanted, now),
        "since": since.isoformat(),
        "until": until.isoformat(),
        "monitoring": watch.monitoring,
        "automation_timing": watch.automations.mode if watch.monitoring else "off",
        **built,
    }


def _build_automations(runs: list[AutomationRun]) -> dict[str, Any]:
    """The period's automations and scripts and their held-up and holding
    runs. A script another run called has its own line too, with who
    called it, while the totals count each run once, through its caller
    (rules AUTO-09, DASH-17). Run in a worker thread."""
    by_entity: dict[str, list[AutomationRun]] = {}
    for run in runs:
        by_entity.setdefault(run.entity_id, []).append(run)
    names = {entity_id: own[-1].name for entity_id, own in by_entity.items()}

    def callers(own: list[AutomationRun]) -> list[str]:
        return sorted({names.get(run.called_by, run.called_by) for run in own if run.called_by is not None})

    automations: list[dict[str, Any]] = []
    for entity_id, own in by_entity.items():
        seconds = sorted(run.own_seconds for run in own)
        slowest = max(own, key=lambda run: run.own_seconds)
        automations.append({
            "called": sum(1 for run in own if run.called_by is not None),
            "called_by": callers(own),
            "entity_id": entity_id,
            "name": own[-1].name,
            "kind": own[-1].kind,
            "runs": len(own),
            "delayed": sum(1 for run in own if run.delayed_by or run.queued),
            "delaying": sum(1 for run in own if run.delaying),
            "usual_seconds": round(statistics.median(seconds), 4),
            "slowest_seconds": round(slowest.own_seconds, 4),
            "slowest_started": slowest.started.isoformat(),
        })
    automations.sort(key=lambda a: (-(int(a["delayed"]) + int(a["delaying"])), -float(a["slowest_seconds"]), str(a["name"])))
    stalled = [run for run in runs if run.stalled or run.queued]
    listed = []
    for run in sorted(stalled, key=lambda run: run.started, reverse=True)[:RUNS_LISTED_AT_MOST]:
        found = run.as_dict()
        listed.append({
            "entity_id": run.entity_id,
            "name": run.name,
            "kind": run.kind,
            "called_by": None if run.called_by is None else names.get(run.called_by, run.called_by),
            "started": found["started_utc"],
            "own_seconds": found["own_seconds"],
            "normal_seconds": found["normal_seconds"],
            "stages": found["stages"],
            "slowest_steps": found["slowest_steps"][:3],
            "delayed_by": list(run.delayed_by),
            "delaying": list(run.delaying),
            "queued_seconds": round(run.queued_seconds, 4) if run.queued else 0,
            # What set it off, each stall that held it, and whether someone
            # may have felt it (rules AUTO-11, LOOP-18).
            "trigger": run.trigger,
            "held": [dict(entry) for entry in run.held],
            "held_seconds": (felt := run_felt(run.trigger, run.held))[0],
            "felt": felt[1],
        })
    own_runs = [run for run in runs if run.called_by is None]
    return {
        "automations": automations, "runs": listed,
        "runs_total": len(own_runs), "stalled_runs": sum(1 for run in own_runs if run.stalled),
        "queued_runs": sum(1 for run in own_runs if run.queued),
    }


# ------------------------------------------------------------ devices

# Device Sentinel's domain, and the first version whose answers carry
# all the Devices view shows (rule DASH-20).
DEVICE_SENTINEL = "device_sentinel"
DEVICE_SENTINEL_FROM = "0.31.6"
DEVICE_SENTINEL_URL = "https://github.com/TheThinkingHome/device_sentinel"
# A device's answers a reply lists at most, newest first.
ANSWERS_LISTED_AT_MOST = 500


def _median(values: list[int]) -> int | None:
    return round(statistics.median(values)) if values else None


async def async_device_sentinel(hass: HomeAssistant) -> dict[str, Any]:
    """Whether Device Sentinel is set up here, at a version whose answers
    the Devices view can show (rule DASH-20)."""
    version: str | None = None
    if hass.config_entries.async_entries(DEVICE_SENTINEL):
        try:
            version = str((await async_get_integration(hass, DEVICE_SENTINEL)).version or "") or None
        except IntegrationNotFound:
            version = None
    ready = False
    if version is not None:
        try:
            ready = bool(AwesomeVersion(version) >= AwesomeVersion(DEVICE_SENTINEL_FROM))
        except AwesomeVersionException:
            ready = False
    return {"version": version, "ready": ready, "needed": DEVICE_SENTINEL_FROM, "url": DEVICE_SENTINEL_URL}


def _device_key(item: Answer | KeptCommand) -> str:
    """A device by its id in Home Assistant, or by its entity when it has
    none."""
    return item.device_id or item.entity_id


# A kept command and Device Sentinel's answer this close in time, to the
# same entity, are the same command (rule LOOP-17).
SAME_COMMAND_SECONDS = 2.0


@dataclass(slots=True)
class _Pair:
    """One command to a device: kept by Latency Sentinel, answered by
    Device Sentinel, or both (rules LOOP-19, DASH-20)."""

    command: KeptCommand | None
    answer: Answer | None

    @property
    def sent_utc(self) -> str:
        return self.command.sent_utc if self.command is not None else self.answer.sent_utc  # type: ignore[union-attr]

    @property
    def item(self) -> Answer | KeptCommand:
        return self.command if self.command is not None else self.answer  # type: ignore[return-value]


def _pairs(commands: list[KeptCommand], answers: list[Answer], device: str | None = None) -> list[_Pair]:
    """Each command with its answer, if Device Sentinel sent one, and
    each answer whose command was not kept (those before layout 16), oldest
    first; only one device's when `device` is given. Only commands to an
    entity on a device are listed: a helper such as a timer is not a
    device. Each entity's commands and answers are walked once in time
    order, each answer taking the nearest command not yet answered within
    2 seconds."""
    pairs: list[_Pair] = []
    commands_of: dict[str, list[tuple[datetime, _Pair]]] = {}
    for command in commands:
        if not command.device_id or (device is not None and _device_key(command) != device):
            continue
        pair = _Pair(command, None)
        pairs.append(pair)
        commands_of.setdefault(command.entity_id, []).append((datetime.fromisoformat(command.sent_utc), pair))
    answers_of: dict[str, list[tuple[datetime, Answer]]] = {}
    for answer in answers:
        if device is not None and _device_key(answer) != device:
            continue
        answers_of.setdefault(answer.entity_id, []).append((datetime.fromisoformat(answer.sent_utc), answer))
    apart_at_most = timedelta(seconds=SAME_COMMAND_SECONDS)
    for entity_id, own_answers in answers_of.items():
        own_answers.sort(key=lambda item: item[0])
        own_commands = sorted(commands_of.get(entity_id, ()), key=lambda item: item[0])
        first = 0
        for sent, answer in own_answers:
            while first < len(own_commands) and own_commands[first][0] < sent - apart_at_most:
                first += 1
            best: _Pair | None = None
            nearest = apart_at_most
            i = first
            while i < len(own_commands) and own_commands[i][0] <= sent + apart_at_most:
                at, pair = own_commands[i]
                if pair.answer is None and abs(at - sent) <= nearest:
                    best, nearest = pair, abs(at - sent)
                i += 1
            if best is not None:
                best.answer = answer
            else:
                pairs.append(_Pair(None, answer))
    pairs.sort(key=lambda pair: datetime.fromisoformat(pair.sent_utc))
    return pairs


def _home_ms(pair: _Pair) -> int:
    """Home Assistant's own part of a command, from Latency Sentinel's own
    timing when it kept the command."""
    if pair.command is not None:
        return pair.command.home_ms
    return pair.answer.home_ms if pair.answer is not None else 0


def _totals(days: list[ResponseDay], pairs: list[_Pair]) -> list[dict[str, Any]]:
    """Each integration's commands to devices over the period, as the
    devices' rows count them, with Device Sentinel's answers from the daily
    counts where it sent any, most commands first (rule DASH-20)."""
    by: dict[str, ResponseDay] = {}
    times: dict[str, list[int]] = {}
    for day in days:
        total = by.setdefault(day.integration, ResponseDay(integration=day.integration))
        total.add(day)
        times.setdefault(day.integration, []).extend(day.device_ms)
    sent: dict[str, list[int]] = {}
    for pair in pairs:
        sent.setdefault(pair.item.integration, []).append(_home_ms(pair))
    found: list[dict[str, Any]] = []
    for integration in by.keys() | sent.keys():
        answered = by.get(integration)
        home = sent.get(integration, [])
        found.append({
            "integration": integration,
            "commands": len(home),
            "home_typical_ms": _median(home),
            "answers": answered.events if answered else 0,
            "typical_ms": _median(times.get(integration, [])),
            "no_answer": answered.no_response if answered else 0,
            "failed": answered.failed if answered else 0,
            "held_under_half_second": answered.touched_under_half_second if answered else 0,
            "held_half_to_one_second": answered.touched_half_to_one_second if answered else 0,
            "held_one_second_or_more": answered.touched_one_second_or_more if answered else 0,
        })
    found.sort(key=lambda t: (-int(t["commands"]), str(t["integration"])))
    return found


def _build_devices(commands: list[KeptCommand], answers: list[Answer]) -> dict[str, Any]:
    """Each integration's commands, then one row for each device that got
    commands, those Device Sentinel timed slowest first, then the rest by
    the most commands (rules LOOP-19, DASH-20). Run in a worker thread."""
    pairs = _pairs(commands, answers)
    by: dict[str, list[_Pair]] = {}
    for pair in pairs:
        by.setdefault(_device_key(pair.item), []).append(pair)
    rows: list[dict[str, Any]] = []
    for key, own in by.items():
        device = [p.answer.device_ms for p in own if p.answer is not None and p.answer.device_ms is not None]
        last = own[-1].item
        rows.append({
            "device": key,
            "device_id": last.device_id,
            "entity_id": last.entity_id,
            "integration": last.integration,
            "commands": len(own),
            "answered": sum(1 for p in own if p.answer is not None),
            "typical_ms": _median(device),
            "longest_ms": max(device) if device else None,
            "home_typical_ms": _median([_home_ms(p) for p in own]),
            "held": sum(
                1 for p in own
                if (p.command is not None and p.command.held_ms) or (p.answer is not None and p.answer.held_ms)
            ),
            "no_answer": sum(1 for p in own if p.answer is not None and p.answer.outcome == responses.NO_RESPONSE),
            "failed": sum(
                1 for p in own
                if (p.answer is not None and p.answer.outcome == responses.FAILED)
                or (p.command is not None and p.command.failed)
            ),
            "last_sent": own[-1].sent_utc,
        })
    rows.sort(key=lambda r: (r["typical_ms"] is None, -(r["typical_ms"] or 0), -r["commands"], r["device"]))
    return {"pairs": pairs, "rows": rows}


def _device_names(hass: HomeAssistant, rows: list[dict[str, Any]]) -> None:
    """Each device by the name Home Assistant shows, with the page it
    opens on (rules DASH-04, DASH-15)."""
    devices = dr.async_get(hass)
    for row in rows:
        found = devices.async_get(row["device_id"]) if row["device_id"] else None
        if found is not None:
            row["name"] = found.name_by_user or found.name or row["entity_id"]
            row["link"] = f"/config/devices/device/{found.id}"
        else:
            state = hass.states.get(row["entity_id"])
            row["name"] = str(state.attributes.get("friendly_name") or row["entity_id"]) if state else row["entity_id"]
            row["link"] = None


async def async_devices(
    hass: HomeAssistant, watch: LoopWatch, period: str = "today", day: str | None = None
) -> dict[str, Any]:
    """Each integration's commands in a period, with Device Sentinel's
    answers where it sent any, then one row for each device that got
    commands (rules LOOP-19, DASH-20). Read only when the Devices view asks
    (rule DASH-02)."""
    period, wanted, since, until, now = _window(period, day)
    first, last = dt_util.as_local(since).date(), dt_util.as_local(until).date()
    days = await watch.async_period_answer_days(first, last)

    def build(commands: list[KeptCommand], answers: list[Answer]) -> dict[str, Any]:
        built = _build_devices(commands, answers)
        return {"totals": _totals(days, built["pairs"]), "rows": built["rows"]}

    built = await watch.async_with_period_commands(since, until, build)
    totals, rows = built["totals"], built["rows"]
    names = await async_names(hass, {t["integration"] for t in totals} | {r["integration"] for r in rows})
    for total in totals:
        total["name"] = names.get(total["integration"], total["integration"])
    for row in rows:
        row["integration_name"] = names.get(row["integration"], row["integration"])
        # What Device Sentinel says of the device now (rule LOOP-20).
        row["device_sentinel_now"] = watch.device_states.now_of(row["device_id"]) if row["device_id"] else None
    _device_names(hass, rows)
    return {
        "period": period,
        **_steps(period, wanted, now),
        "since": since.isoformat(),
        "until": until.isoformat(),
        # The daily counts run from midnight to midnight, so over the
        # last 24 hours they cover yesterday and today whole.
        "totals_from": first.isoformat(),
        "totals_to": last.isoformat(),
        "device_sentinel": await async_device_sentinel(hass),
        "totals": totals,
        "devices": rows,
    }


def _answer_row(pair: _Pair) -> dict[str, Any]:
    """One command, with the parts of its bar: Home Assistant's own part,
    a stall's hold and, where Device Sentinel answered, the device's time.
    Where a stall held an answer kept before layout 13 is not known, so
    its hold is not shown apart."""
    command, answer = pair.command, pair.answer
    if command is not None:
        home = command.turn_ms + command.running_ms
        stall: int | None = command.held_ms + ((answer.answer_held_ms or 0) if answer is not None else 0)
        held_by = command.held_by or (answer.held_by if answer is not None else "")
    elif answer is not None:
        known = answer.home_held_ms is not None
        stall = (answer.home_held_ms or 0) + (answer.answer_held_ms or 0) if known else None
        home = max(answer.home_ms - (answer.home_held_ms or 0), 0) if known else answer.home_ms
        held_by = answer.held_by
    else:
        home, stall, held_by = 0, None, ""
    item = pair.item
    return {
        "sent": pair.sent_utc,
        "entity_id": item.entity_id,
        "who": item.who,
        "service": (command.service if command is not None and command.service else "")
        or (answer.service if answer is not None else ""),
        "answered": answer is not None,
        "outcome": answer.outcome if answer is not None else "",
        "failed": bool(command is not None and command.failed),
        "home_ms": home,
        "stall_ms": stall,
        "held_ms": answer.held_ms if answer is not None else None,
        "held_by": held_by,
        "device_ms": answer.device_ms if answer is not None else None,
        "usual_ms": answer.usual_ms if answer is not None else None,
        "waited_ms": answer.waited_ms if answer is not None else None,
        "late": bool(answer is not None and answer.late),
        "upstream_down": answer.upstream_down if answer is not None else "",
        # The step of the run that sent it, and what Device Sentinel said
        # of the device then (rules LOOP-19, LOOP-20).
        "step": command.step if command is not None else "",
        "device_state": device_states.stopped_words(command.device_state) if command is not None else "",
    }


def sender_of(hass: HomeAssistant, who: str, names: dict[str, str]) -> dict[str, str | None]:
    """Who sent a command, by the name Home Assistant shows, with the page
    of its traces for an automation, or the integration's own page (rules
    DASH-15, DASH-20)."""
    if not who or who in commands.NOT_LOOKED_UP:
        return {"name": None, "link": None}
    if "." not in who:
        page = f"/config/integrations/integration/{who}" if hass.config_entries.async_entries(who) else None
        return {"name": names.get(who, who), "link": page}
    state = hass.states.get(who)
    name = str(state.attributes.get("friendly_name") or who) if state is not None else who
    link: str | None = None
    if who.startswith("automation."):
        found = er.async_get(hass).async_get(who)
        link = f"/config/automation/trace/{found.unique_id}" if found and found.unique_id else None
    elif who.startswith("script."):
        link = f"/config/script/trace/{who}"
    return {"name": name, "link": link}


async def async_device_answers(
    hass: HomeAssistant, watch: LoopWatch, device: str, period: str = "today", day: str | None = None
) -> dict[str, Any]:
    """One device's commands in a period, newest first, each with Device
    Sentinel's answer where it sent one, read when the device is opened
    (rules DASH-02, DASH-20)."""
    period, _wanted, since, until, _now = _window(period, day)

    def build(commands: list[KeptCommand], answers: list[Answer]) -> dict[str, Any]:
        own = _pairs(commands, answers, device)
        return {
            "answers_total": len(own),
            "answers": [_answer_row(p) for p in reversed(own[-ANSWERS_LISTED_AT_MOST:])],
        }

    built = await watch.async_with_period_commands(since, until, build)
    domains = {a["held_by"] for a in built["answers"] if a["held_by"]}
    domains |= {a["upstream_down"] for a in built["answers"] if a["upstream_down"]}
    domains |= {a["who"] for a in built["answers"] if a["who"] and a["who"] not in commands.NOT_LOOKED_UP and "." not in a["who"]}
    names = await async_names(hass, domains)
    senders: dict[str, dict[str, str | None]] = {}
    for answer in built["answers"]:
        answer["held_by"] = names.get(answer["held_by"], answer["held_by"]) if answer["held_by"] else ""
        answer["upstream_down"] = (
            names.get(answer["upstream_down"], answer["upstream_down"]) if answer["upstream_down"] else ""
        )
        who = answer["who"]
        if who not in senders:
            senders[who] = sender_of(hass, who, names)
        answer["who_name"] = senders[who]["name"]
        answer["who_link"] = senders[who]["link"]
    return {
        "period": period,
        "device": device,
        "listed_at_most": ANSWERS_LISTED_AT_MOST,
        **built,
    }


def _the_rest(stall: StoredStall, counted: list[tuple[str, int]]) -> list[dict[str, Any]]:
    """The lines that make a pile-up's list add up to the most seen
    waiting: the owners not named, and the work that was not counted. A
    stall kept before the rest was has the two in one line (rule
    LOOP-12)."""
    others = dict(counted).get(OTHERS)
    lines = [{"name": "Other sources", "count": others}] if others else []
    if stall.seen_by == SEEN_BY_WORKERS or not counted:
        return lines
    uncounted = (stall.waiting_peak or 0) - sum(count for _owner, count in counted)
    if uncounted > 0:
        whole = others is not None or len(counted) < OWNERS_NAMED
        lines.append({"name": "Not counted" if whole else "Other sources, or not counted", "count": uncounted})
    return lines


async def async_stall(hass: HomeAssistant, watch: LoopWatch, ended_ms: int) -> dict[str, Any] | None:
    """One stall in full: where Home Assistant was held, how it was seen,
    and how long Python's garbage collection ran inside it (rule DASH-18)."""
    ended = datetime.fromtimestamp(ended_ms / 1000, tz=dt_util.UTC)
    stall = await watch.async_find_stall(ended)
    if stall is None:
        return None
    domain = stall.integration or "unknown"
    # A pile-up names whose work was waiting, kept as "domain: N waiting"
    # (rule LOOP-12).
    waiting = [line.split(": ", 1) for line in stall.where] if stall.waiting_peak else []
    counted = [(owner, int(count.split(" ", 1)[0])) for owner, count in waiting if count.split(" ", 1)[0].isdigit()]
    owners = [(owner, count) for owner, count in counted if owner != OTHERS]
    running = came_upon(stall.where) if stall.integration == "python" else None
    names = await async_names(hass, {domain, running or domain} | {owner for owner, _count in owners})
    kind = stall_kind(stall.integration)
    return {
        "ended": stall.ended_utc,
        "seconds": round(stall.seconds, 4),
        "during_start_up": stall.during_start_up,
        "cause": names[domain],
        "kind": kind,
        "link": (
            f"/config/integrations/integration/{domain}"
            if kind == "integration" and hass.config_entries.async_entries(domain)
            else None
        ),
        "library": shown_library(stall),
        "where": list(stall.where),
        "seen_by": stall.seen_by,
        "snapshots": stall.snapshots,
        "look_seconds": stall.look_seconds,
        "cleared_seconds": stall.cleared_seconds,
        "waiting_peak": stall.waiting_peak,
        "waiting_owners": [
            *({"name": names[owner], "count": count} for owner, count in owners),
            *_the_rest(stall, counted),
        ],
        # Whose code was running when the garbage collection a stall is
        # named for came (rule CAUSE-08).
        "came_upon": names[running] if running else None,
        "working_on": working_on_name(hass, stall.working_on) if stall.working_on else None,
        "why": None if stall.waiting_peak else why_of(stall.where, stall.integration),
        "outline": outline_shown(
            hass, stall.outline, stall.outline_mode, stall.seconds,
            stall.cleared_seconds if stall.integration == "python" else None,
        ),
    }


def outline_shown(
    hass: HomeAssistant, outline: Any, mode: str | None, seconds: float, collected: float | None = None
) -> dict[str, Any] | None:
    """A stall's outline as Details draws it (rule CAUSE-11): each step
    by the name Home Assistant shows, its entity ID beside it, its depth
    and its time; how many of each kind are not listed; then the stall's
    own code, the time inside the stall that no step holds. `collected`
    is how much of a stall named for garbage collection that was."""
    if not outline:
        return None
    steps = []
    for depth, kind, name, step_seconds in outline:
        if kind.startswith(OUTLINE_MORE):
            # The steps of one kind not listed, by number and time.
            steps.append({
                "depth": depth, "kind": kind.removeprefix(OUTLINE_MORE), "name": None, "id": None,
                "seconds": step_seconds, "more": int(name) if str(name).isdigit() else 0,
            })
            continue
        state = hass.states.get(name) if isinstance(name, str) and "." in name and " " not in name else None
        steps.append({
            "depth": depth,
            "kind": kind,
            "name": state.name if state is not None else name,
            "id": name if state is not None else None,
            "seconds": step_seconds,
        })
    held = sum(step_seconds for depth, _kind, _name, step_seconds in outline if depth == 0)
    own = max(seconds - held, 0.0)
    unseen = _unseen_collection(outline, collected, own)
    if unseen >= SHORTEST_KEPT_SECONDS:
        steps.append({"depth": 0, "kind": OUTLINE_GARBAGE, "name": None, "id": None, "seconds": round(unseen, 4)})
        own -= unseen
    return {"mode": mode or OUTLINE_TIMED, "steps": steps, "own_seconds": round(own, 4)}


# An automation set off and a script step are one part of a cause's time.
SPLIT_AUTOMATIONS = "automation"


def _unseen_collection(outline: Any, collected: float | None, own: float) -> float:
    """How much of the time no step holds was garbage collection that no
    step says: one that came in another thread stops the loop too, and
    has no step of its own (rule CAUSE-08)."""
    told = sum(s for _depth, kind, _name, s in outline if kind.removeprefix(OUTLINE_MORE) == OUTLINE_GARBAGE)
    return min(max((collected or 0.0) - told, 0.0), own)


def outline_split(outline: Any, seconds: float, collected: float | None = None) -> dict[str, float] | None:
    """Where a stall's time went, from its outline (rule DASH-13): each
    step's time less the steps inside it, by kind; the rest is the
    cause's own code. `collected` is how much of a stall named for
    garbage collection that was. None for a stall with no outline."""
    if not outline:
        return None
    steps = list(outline)
    split = {
        OUTLINE_TEMPLATE: 0.0, OUTLINE_STATE: 0.0, SPLIT_AUTOMATIONS: 0.0, OUTLINE_GARBAGE: 0.0,
        OUTLINE_UNSEEN: 0.0, "own": 0.0,
    }
    for index, (depth, kept_kind, _name, step_seconds) in enumerate(steps):
        kind = kept_kind.removeprefix(OUTLINE_MORE)
        inner = 0.0
        for later_depth, _kind, _later_name, later_seconds in steps[index + 1:]:
            if later_depth <= depth:
                break
            if later_depth == depth + 1:
                inner += later_seconds
        part = SPLIT_AUTOMATIONS if kind in (OUTLINE_AUTOMATION, OUTLINE_SCRIPT_STEP) else kind
        split[part] = split.get(part, 0.0) + max(step_seconds - inner, 0.0)
    held = sum(step_seconds for depth, _kind, _name, step_seconds in steps if depth == 0)
    split["own"] = max(seconds - held, 0.0)
    unseen = _unseen_collection(steps, collected, split["own"])
    split["own"] -= unseen
    split[OUTLINE_GARBAGE] += unseen
    return split


def working_on_name(hass: HomeAssistant, subject: str) -> dict[str, str]:
    """What a stall was working on, as Home Assistant shows it (rules
    CAUSE-09, DASH-04): an entity by its name, with its entity ID beside
    it; a service call by its domain and service."""
    kind, _, value = subject.partition(":")
    if kind == "entity":
        state = hass.states.get(value)
        found = er.async_get(hass).async_get(value)
        name = (state.name if state is not None else None) or (found.name or found.original_name if found else None)
        return {"name": str(name or value), "id": value}
    return {"name": value, "id": value}


def _add_links(hass: HomeAssistant, built: dict[str, Any]) -> None:
    """Where each name opens in Home Assistant (rule DASH-15): an
    integration set up on this house opens its own page, an automation
    its traces. Anything else is its name in plain words."""
    for cause in built["causes"]:
        domain = cause.pop("domain")
        cause["link"] = (
            f"/config/integrations/integration/{domain}"
            if cause["kind"] == "integration" and hass.config_entries.async_entries(domain)
            else None
        )
    registry = er.async_get(hass)
    links: list[str | None] = []
    for entity_id in built.pop("automation_entities"):
        entry = registry.async_get(entity_id) if entity_id.startswith("automation.") else None
        links.append(f"/config/automation/trace/{entry.unique_id}" if entry and entry.unique_id else None)
    built["automation_links"] = links


# How many of the integrations slowest to set up are named beside
# "Home Assistant started"; the rest are counted.
SLOWEST_NAMED = 3


def _events_in_words(
    happenings: list[Happening], names: dict[str, str], steps: dict[int, str] | None = None
) -> list[dict[str, str]]:
    """What happened, newest first, in plain words (rule EVT-02). The
    integrations slow to set up are told with the start they belong to,
    slowest first, so a restart is one line, not twenty."""
    slow: dict[datetime, list[Happening]] = {}
    for happening in happenings:
        # Latency Sentinel's own set-up is never told (rule EVT-03), nor
        # one a build before that rule kept.
        if happening.kind == events.SLOW_SET_UP and happening.subject != DOMAIN:
            slow.setdefault(happening.at, []).append(happening)
    # An integration that keeps failing the same way is told once, until
    # it loads or unloads or Home Assistant starts or stops (rule EVT-04);
    # a build before that rule kept each retry.
    repeated: set[int] = set()
    # Each failing integration: how it failed, when that moment began,
    # and whether that moment was a repeat.
    failing: dict[str, tuple[str, datetime, bool]] = {}
    for happening in sorted(happenings, key=lambda h: h.at):
        if happening.kind in (events.STARTED, events.STOPPING):
            failing.clear()
        elif happening.kind in (events.LOADED, events.UNLOADED):
            failing.pop(happening.subject, None)
        elif happening.kind == events.FAILED:
            before = failing.get(happening.subject)
            if before is not None and before[0] == happening.detail:
                # Several entries failing in one moment are one line with
                # a count; a later moment failing the same way is a repeat.
                if (happening.at - before[1]).total_seconds() < SAME_MOMENT_SECONDS:
                    repeat = before[2]
                else:
                    repeat = True
                    before = (happening.detail, happening.at, True)
            else:
                repeat = False
                before = (happening.detail, happening.at, False)
            failing[happening.subject] = before
            if repeat:
                repeated.add(id(happening))
    told: list[dict[str, str]] = []
    took = lengths(happenings)
    # Each line told, by what it says, with when it happened and how many.
    groups: dict[tuple[str, str, str], tuple[datetime, dict[str, str], list[int]]] = {}
    # Newest first; those of one moment keep the order they happened in.
    for happening in sorted(happenings, key=lambda h: h.at, reverse=True):
        if happening.kind == events.SLOW_SET_UP or id(happening) in repeated:
            continue
        # One integration with several entries does the same thing for each
        # at once: told once, with how many (rule EVT-04).
        key = (happening.kind, happening.subject, happening.detail)
        group = groups.get(key)
        if group is not None and (group[0] - happening.at).total_seconds() < SAME_MOMENT_SECONDS:
            group[2][0] += 1
            group[1]["words"] = f"{group[1]['base']} ({group[2][0]})"
            continue
        words = _told(happening, names, steps or {}, slow.get(happening.at) or [])
        line: dict[str, Any] = {
            "at": happening.at.isoformat(), "kind": happening.kind, "words": words, "base": words,
            "group": group_of(happening.kind, happening.subject),
        }
        if happening.kind in (commands.HELD, responses.RESPONSE, *floods.KINDS) and (links := command_links(happening.detail, words)):
            line["links"] = links
        # How long it took, and whether its time opens it in full (rule
        # DASH-28): a start after a crash has no length but still has
        # the integrations slow to set up.
        if (length := took.get(id(happening))) is not None:
            line["seconds"] = round(length, 4)
        if length is not None or (happening.kind == events.STARTED and slow.get(happening.at)):
            line["opens"] = True
        if happening.kind == commands.HELD and (felt := command_felt(happening.detail)[0]):
            # Someone may have felt it (rules LOOP-18, DASH-26).
            line["felt"] = felt
        told.append(line)
        groups[key] = (happening.at, line, [1])
    for event in told:
        del event["base"]
    return told


def backup_windows(happenings: list[Happening], now: float | None = None) -> list[tuple[float, float]]:
    """When each of Home Assistant's own backups ran, from its start to
    its finish, in seconds since 1970; one not yet finished runs to now
    (rule DASH-21)."""
    windows: list[tuple[float, float]] = []
    began: float | None = None
    for happening in sorted(happenings, key=lambda h: h.at):
        if happening.kind == events.BACKUP_STARTED:
            began = happening.at.timestamp()
        elif happening.kind == events.BACKUP_FINISHED and began is not None:
            windows.append((began, happening.at.timestamp()))
            began = None
    if began is not None:
        windows.append((began, now if now is not None else dt_util.utcnow().timestamp()))
    return windows


def _during_backup(windows: list[tuple[float, float]], ended: float, seconds: float) -> bool:
    """Whether a stall overlapped a backup. The backups are in order and
    one at a time, so only the last to start before the stall ended can
    overlap it, found by halving rather than by reading each."""
    at = bisect.bisect_right(windows, (ended, math.inf)) - 1
    return at >= 0 and windows[at][1] >= ended - seconds


def _build_rows(
    stalls: list[StoredStall], runs: list[StoredRunSpan], names: dict[str, str],
    backups: list[tuple[float, float]] | None = None,
) -> dict[str, Any]:
    """The period's figures and its rows, newest first, each pointing
    into lists of names sent once (rule DASH-09). Run in a worker thread."""
    backups = backups or []
    # Waits for the worker threads are listed but are not stalls: Home
    # Assistant still responded (rule LOOP-13).
    workers = [stall for stall in stalls if stall.seen_by == SEEN_BY_WORKERS]
    stalls = [stall for stall in stalls if stall.seen_by != SEEN_BY_WORKERS]
    running = [stall for stall in stalls if not stall.during_start_up]
    listed = sorted(stalls + workers, key=lambda stall: stall.ended_utc)
    index_of_runs = _RunIndex(runs)
    causes: list[dict[str, str]] = []
    cause_index: dict[str, int] = {}
    libraries: list[str] = []
    library_index: dict[str, int] = {}
    automations: list[tuple[str, str]] = []
    automation_index: dict[str, int] = {}
    doings: list[str] = []
    doing_index: dict[str, int] = {}
    working: list[str] = []
    working_index: dict[str, int] = {}
    whose: list[str] = []
    whose_index: dict[str, int] = {}
    whys: list[str] = []
    why_index: dict[str, int] = {}

    def index(table: list, lookup: dict, key: str, entry: Any) -> int:
        if key not in lookup:
            lookup[key] = len(table)
            table.append(entry)
        return lookup[key]

    # Each cause's share of the period (rule DASH-13): those after start-up
    # are counted, held up, longest and typical; those while starting are
    # counted apart, as everywhere else.
    by_domain: dict[str, list[float]] = {}
    starting: dict[str, int] = {}
    # Each cause's stalls that overlapped a backup (rule DASH-21).
    in_backups: dict[str, int] = {}
    # Where each cause's time went, from the stalls with an outline
    # (rule DASH-13).
    splits: dict[str, dict[str, float]] = {}
    for stall in stalls:
        domain = stall.integration or "unknown"
        if stall.during_start_up:
            starting[domain] = starting.get(domain, 0) + 1
        else:
            by_domain.setdefault(domain, []).append(stall.seconds)
            collected = stall.cleared_seconds if domain == "python" else None
            if (split := outline_split(getattr(stall, "outline", None), stall.seconds, collected)) is not None:
                kept = splits.setdefault(domain, {"stalls": 0.0})
                kept["stalls"] += 1
                for part, part_seconds in split.items():
                    kept[part] = kept.get(part, 0.0) + part_seconds
            if backups and _during_backup(
                backups, datetime.fromisoformat(stall.ended_utc).timestamp(), stall.seconds
            ):
                in_backups[domain] = in_backups.get(domain, 0) + 1

    rows = []
    for stall in reversed(listed[-LISTED_AT_MOST:]):
        domain = stall.integration or "unknown"
        upon = came_upon(stall.where_lines()) if domain == "python" else None
        ended = datetime.fromisoformat(stall.ended_utc).timestamp()
        rows.append([
            round(ended * 1000),
            round(stall.seconds, 3),
            1 if stall.during_start_up else 0,
            index(causes, cause_index, domain, {"name": names[domain], "kind": stall_kind(stall.integration), "domain": domain}),
            index(libraries, library_index, library, library) if (library := shown_library(stall)) else -1,
            [index(automations, automation_index, n, (n, e))
             for n, e in index_of_runs.during(upon or domain, ended, stall.seconds)],
            # How long garbage collection ran inside it, or 0 (rule CAUSE-08).
            round(stall.cleared_seconds, 2) if stall.cleared_seconds else 0,
            # For a pile-up, the most pieces of work seen waiting, or for
            # a wait for the workers the most jobs seen waiting, or 0
            # (rules LOOP-12, LOOP-13).
            stall.waiting_peak or 0,
            # 1 for a wait for the workers, which is not a stall.
            1 if stall.seen_by == SEEN_BY_WORKERS else 0,
            # What the integration was doing, or -1 (rule DASH-06).
            index(doings, doing_index, doing, doing)
            if stall.seen_by != SEEN_BY_WORKERS and not stall.waiting_peak
            and (doing := doing_of(domain, stall.where_lines())) else -1,
            # The entity or service call it was working on, or -1
            # (rule CAUSE-09).
            index(working, working_index, stall.working_on, stall.working_on) if stall.working_on else -1,
            # Why, in plain words, or -1 (rule CAUSE-10); not for a wait
            # for the workers, which names whose jobs waited.
            index(whys, why_index, why, why)
            if stall.seen_by != SEEN_BY_WORKERS
            and (why := why_of(stall.where_lines(), stall.integration)) else -1,
            # 1 if it overlapped one of Home Assistant's own backups
            # (rule DASH-21).
            1 if backups and _during_backup(backups, ended, stall.seconds) else 0,
            # Whose code a garbage collection came upon, or -1 (rule
            # CAUSE-08).
            index(whose, whose_index, upon, names.get(upon, upon)) if upon else -1,
        ])
    by_cause: list[dict[str, Any]] = []
    for domain in by_domain.keys() | starting.keys():
        lengths = sorted(by_domain.get(domain, []))
        by_cause.append({
            "cause": index(causes, cause_index, domain, {"name": names[domain], "kind": stall_kind(domain), "domain": domain}),
            "stalls": len(lengths),
            "during_backups": in_backups.get(domain, 0),
            "start_up_stalls": starting.get(domain, 0),
            "held_seconds": round(sum(lengths), 3),
            "longest_seconds": round(lengths[-1], 3) if lengths else 0.0,
            "typical_seconds": round(statistics.median(lengths), 3) if lengths else 0.0,
            "split": {part: (int(value) if part == "stalls" else round(value, 3)) for part, value in splits[domain].items()}
            if domain in splits else None,
        })
    by_cause.sort(key=lambda row: (-row["held_seconds"], -row["start_up_stalls"], row["cause"]))
    return {
        "by_cause": by_cause,
        "figures": {
            # Stalls while Home Assistant starts are counted apart, as on
            # the sensors (rule LOOP-04); the time held up and the longest
            # count only those after it.
            "stalls": len(running),
            "start_up_stalls": len(stalls) - len(running),
            "held_seconds": round(sum(stall.seconds for stall in running), 3),
            "longest_seconds": round(max((stall.seconds for stall in running), default=0.0), 3),
            # The longest stall, the newest of equals, so its figure can
            # open it (rule DASH-26); None with none.
            "longest_at": round(datetime.fromisoformat(max(running, key=lambda s: (s.seconds, s.ended_utc)).ended_utc)
                                .timestamp() * 1000) if running else None,
            # Waits for the worker threads, listed apart (rule LOOP-13).
            "workers_busy": len(workers),
        },
        "rows": rows,
        "causes": causes,
        "libraries": libraries,
        "doings": doings,
        "working_on": working,
        "whys": whys,
        "came_upon": whose,
        "automations": [name for name, _ in automations],
        "automation_entities": [entity_id for _, entity_id in automations],
    }
