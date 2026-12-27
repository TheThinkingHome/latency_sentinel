# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/lines.py, Version: 0.1.5 (2026-12-27)

"""How long what a coloured line tells took (rule DASH-28). Nothing is
recorded for it: each length is in the line as kept, or is the time since
the line that began it. A line that tells of one moment has no length."""

from __future__ import annotations

import contextlib

from . import commands, device_states, events, floods, responses, updates
from .events import Happening

# Where each kind keeps its length: which part, and how many of its units
# are a second.
_KEPT_IN: dict[str, tuple[int, int]] = {
    events.RECORDER_BEHIND: (1, 1000),
    commands.HELD: (3, 1000),
    updates.WORKING: (2, 1000),
    updates.SLOW: (1, 1000),
    updates.USUAL_PACE: (2, 1000),
    device_states.UPSTREAM_RESTORED: (2, 1),
    floods.FLOOD: (5, 1000),
    floods.FLOOD_OVER: (5, 1000),
}
# The line that ends something, and the one that began it. Any other line
# of these kinds between the two breaks the pair.
_ENDS: dict[str, str] = {events.STARTED: events.STOPPING, events.BACKUP_FINISHED: events.BACKUP_STARTED}


def _kept_length(happening: Happening) -> float | None:
    """The length a line keeps in itself, in seconds."""
    parts = happening.detail.split("|")
    with contextlib.suppress(IndexError, ValueError):
        if happening.kind == responses.RESPONSE:
            if parts[3] == responses.NO_RESPONSE:
                return int(parts[7]) / 1000 if parts[7] else None
            return (int(parts[4]) + int(parts[5])) / 1000 if parts[5] else None
        if happening.kind in _KEPT_IN:
            part, a_second = _KEPT_IN[happening.kind]
            return int(parts[part]) / a_second
    return None


def lengths(happenings: list[Happening]) -> dict[int, float]:
    """Each line's length in seconds, by the happening it tells; those
    that tell of one moment, or whose beginning is not among them, are
    left out."""
    found: dict[int, float] = {}
    began: dict[str, Happening] = {}
    for happening in sorted(happenings, key=lambda h: h.at):
        length = _kept_length(happening)
        if happening.kind in _ENDS.values():
            began[happening.kind] = happening
        elif happening.kind in _ENDS and (first := began.pop(_ENDS[happening.kind], None)) is not None:
            length = (happening.at - first.at).total_seconds()
        if length is not None:
            found[id(happening)] = length
    return found
