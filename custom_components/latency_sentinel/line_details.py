# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/line_details.py, Version: 0.1.5 (2026-12-27)

"""One coloured line in full, for the Details view (rule DASH-28): its
length, what it keeps with a label for each, the parts of its time, and
the stalls inside it. Read only when it is opened."""

from __future__ import annotations

import contextlib
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant

from . import commands, device_states, events, figures, floods, responses, updates
from .cause import SEEN_BY_WORKERS
from .events import Happening
from .lines import lengths
from .recorder_watch import INTEGRATION_STEP

if TYPE_CHECKING:
    from .loop_watch import LoopWatch

# How far back the line that began it is looked for, for one line in full.
_LOOKED_BACK = timedelta(days=1)
# A stall that ended this soon after may have begun inside.
_LOOKED_ON = timedelta(seconds=30)
# The stalls inside it are listed up to this many, longest first.
STALLS_LISTED = 20
# The heading of a line in full.
_TITLES: dict[str, str] = {
    events.STARTED: "Home Assistant Started",
    events.BACKUP_FINISHED: "Backup",
    events.RECORDER_BEHIND: "History Behind",
    commands.HELD: "Slow Command",
    responses.RESPONSE: "Slow Device",
    updates.WORKING: "Updates Working Again",
    updates.SLOW: "Slow Update",
    updates.USUAL_PACE: "Updates at Their Usual Pace Again",
    device_states.UPSTREAM_RESTORED: "Outage Over",
    floods.FLOOD: "One Command Again and Again",
    floods.FLOOD_OVER: "One Command Again and Again",
}


async def async_line(hass: HomeAssistant, watch: LoopWatch, at: datetime, kind: str) -> dict[str, Any] | None:
    """One coloured line in full, by when it was kept and its kind: how
    long it took, its parts, and the stalls inside it. Read from the file
    when it is opened, never with the list."""
    if kind not in _TITLES:
        return None
    record = await watch.async_period_record(at - _LOOKED_BACK, at + _LOOKED_ON)
    happening = next((h for h in record.happenings if h.kind == kind and h.at == at), None)
    if happening is None:
        return None
    seconds = lengths(record.happenings).get(id(happening))
    # The longest of several updates says nothing of when it was.
    began = at - timedelta(seconds=seconds) if seconds is not None and kind != updates.USUAL_PACE else None
    if began is not None and began < at - _LOOKED_BACK:
        record = await watch.async_period_record(began, at + _LOOKED_ON)
    inside = [
        (datetime.fromisoformat(stall.ended_utc), stall) for stall in record.stalls
        if began is not None and stall.seen_by != SEEN_BY_WORKERS
    ]
    inside = [
        (ended, stall) for ended, stall in inside
        if began is not None and ended > began and ended - timedelta(seconds=stall.seconds) < at
    ]
    own = [happening, *(h for h in record.happenings if h.kind == events.SLOW_SET_UP and h.at == at and kind == events.STARTED)]
    names = await figures.async_names(
        hass, figures.happening_domains(own) | {stall.integration or "unknown" for _ended, stall in inside}
    )
    names.setdefault("homeassistant", "Home Assistant")
    figures.name_worked_on(hass, own, names)
    (line,) = figures._events_in_words(own, names, await figures._held_steps(watch, own))
    facts, bars = _parts(happening, own[1:], names)
    return {
        **line,
        "title": _TITLES[kind],
        "seconds": round(seconds, 4) if seconds is not None else None,
        "began": began.isoformat() if began is not None else None,
        "facts": [list(fact) for fact in facts],
        "bars": [[name, round(length, 4)] for name, length in bars],
        "stalls": [
            {"ended": round(ended.timestamp() * 1000), "seconds": round(stall.seconds, 4),
             "cause": names[stall.integration or "unknown"]}
            for ended, stall in sorted(inside, key=lambda one: one[1].seconds, reverse=True)[:STALLS_LISTED]
        ],
        "stalls_total": len(inside),
        "stalls_seconds": round(sum(stall.seconds for _ended, stall in inside), 4),
    }


def _parts(
    happening: Happening, slow: list[Happening], names: dict[str, str]
) -> tuple[list[tuple[str, str]], list[tuple[str, float]]]:
    """What a line keeps, each with its label, and the parts of its time
    as bars, both only as far as they are known."""
    kind, parts = happening.kind, happening.detail.split("|")
    facts: list[tuple[str, str]] = []
    bars: list[tuple[str, float]] = []
    subject = names.get(happening.subject, happening.subject)
    # Each is added as it is read, so a line kept by an older build, or
    # damaged, still tells what it has.
    with contextlib.suppress(IndexError, ValueError):
        if kind == events.STARTED:
            bars = [
                (names.get(h.subject, h.subject), float(h.detail))
                for h in figures.slowest_first(slow)
            ]
        elif kind == events.RECORDER_BEHIND:
            facts.append(("Furthest Behind", figures.fmt_length(int(parts[0]) / 1000)))
            facts.append(("Most Writes Waiting", f"{int(parts[2]):,}"))
            step = parts[3]
            if step.startswith(INTEGRATION_STEP):
                domain = step.removeprefix(INTEGRATION_STEP)
                facts.append(("The Recorder Was", f"Running work for {names.get(domain, domain)}"))
            elif step in figures.RECORDER_STEPS:
                doing = figures.RECORDER_STEPS[step]
                facts.append(("The Recorder Was", doing[0].upper() + doing[1:]))
            if filled := figures._filled_by(parts[4:7], names):
                facts.append(("What Filled It", filled[0].upper() + filled[1:]))
        elif kind == commands.HELD:
            _add_sender(facts, parts[2], names)
            turn, running, held = (int(part) / 1000 for part in parts[4:7])
            bars = [("Waiting Its Turn", turn), (f"{subject}'s Own Code", running)]
            bars.append((f"Waiting for {subject}", int(parts[8]) / 1000))
            if held > 0:
                facts.append(("Held by a Stall", f"Up to {figures.fmt_length(held)}, {names.get(parts[7], parts[7])}"))
            if parts[10] == "1":
                facts.append(("Result", "Home Assistant reported it failed"))
        elif kind == responses.RESPONSE:
            _add_sender(facts, parts[2], names)
            if len(parts) > 11 and parts[11]:
                facts.append(("Action", parts[11]))
            if parts[6]:
                facts.append(("The Device's Usual Time", figures.fmt_length(int(parts[6]) / 1000)))
            if parts[3] == responses.NO_RESPONSE:
                facts.append(("Result", "The device never answered"))
            elif parts[3] == responses.FAILED:
                facts.append(("Result", "The device reported it failed"))
            elif parts[5]:
                bars = [("Home Assistant", int(parts[4]) / 1000), ("The Device", int(parts[5]) / 1000)]
        elif kind in (updates.WORKING, updates.USUAL_PACE):
            facts.append(("Updates That Failed" if kind == updates.WORKING else "Slow Updates", f"{int(parts[1]):,}"))
        elif kind == updates.SLOW:
            if parts[3]:
                facts.append(("Usual Time", figures.fmt_length(int(parts[3]) / 1000)))
            if parts[2]:
                facts.append(("Updates Every", figures.fmt_length(int(parts[2]) / 1000)))
        elif kind == device_states.UPSTREAM_RESTORED:
            if parts[1]:
                facts.append(("Devices Cut Off", f"{int(parts[1]):,}"))
        elif kind in floods.KINDS:
            facts.append(("Commands", f"{int(parts[4]):,}"))
            facts.append(("Most in a Minute", f"{int(parts[6]):,}"))
            if parts[2]:
                facts.append(("Sent Most", f"{figures._who_words(parts[2], names)}, {int(parts[3]):,} of them"))
    return facts, [(name, length) for name, length in bars if length > 0]


def _add_sender(facts: list[tuple[str, str]], who: str, names: dict[str, str]) -> None:
    said = figures._who_words(who, names) if who else "not known"
    facts.append(("Sent By", said[0].upper() + said[1:] if "." not in said else said))
