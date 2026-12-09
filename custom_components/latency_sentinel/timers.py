# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/timers.py, Version: 0.0.6 (2026-12-09)

"""When Home Assistant meant a clock trigger to run (rule AUTO-10).

Home Assistant runs a fixed time or a time pattern at a point 0.05 to
0.5 s into its second, chosen at random each time the automation starts,
so that many timers do not all run at once. It keeps that point on its own
timer and records it nowhere else. Latency Sentinel reads it from the
timer, once a run has finished, so the run's lateness is exact.

Reading the timer reaches inside Home Assistant. When the timer is not
where it is expected, Latency Sentinel says how late the run was at most,
from the earliest point Home Assistant could have chosen, and writes one
message to the log asking for it to be reported (rule AUTO-10).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import event as ha_event
from homeassistant.util import dt as dt_util

from .const import LOGGER

# The earliest point into its second at which Home Assistant runs a clock
# timer (its own RANDOM_MICROSECOND_MIN).
EARLIEST_SECONDS = 0.05

# How far back a due moment is looked for: a run more than this late is
# not timed from it.
LOOK_BACK_SECONDS = 60

# How deep the search for an automation's timers goes: the automation, the
# triggers it holds, each trigger's timers, and the timer.
SEARCH_DEPTH = 6

ISSUES_URL = "https://github.com/TheThinkingHome/latency_sentinel/issues"
_CLOCK_TIME = re.compile(r"^\d{1,2}:\d{2}(:\d{2})?$")
_TIMER = getattr(ha_event, "_TrackUTCTimeChange", None)


class ClockReader:
    """Reads Home Assistant's own clock timers for an automation."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Nothing is read until a clock trigger's run has finished."""
        self.hass = hass
        self.warned = False

    def timers(self, entity_id: str) -> list[Any] | None:
        """The automation's clock timers, an empty list when it has none,
        or None when Home Assistant does not hold them as expected."""
        try:
            component = self.hass.data.get("automation")
            entity = component.get_entity(entity_id) if component is not None else None
            if entity is None:
                return []
            detach = getattr(entity, "_async_detach_triggers", None)
            if _TIMER is None or not callable(detach):
                self._unreadable(entity_id)
                return None
            found: list[Any] = []
            seen: set[int] = set()
            stack: list[tuple[Any, int]] = [(detach, 0)]
            while stack:
                item, depth = stack.pop()
                if id(item) in seen or depth > SEARCH_DEPTH:
                    continue
                seen.add(id(item))
                if isinstance(item, _TIMER):
                    found.append(item)
                    continue
                owner = getattr(item, "__self__", None)
                if owner is not None:
                    stack.append((owner, depth + 1))
                    continue
                if isinstance(item, list | tuple):
                    stack.extend((part, depth + 1) for part in item)
                    continue
                for cell in getattr(item, "__closure__", None) or ():
                    try:
                        stack.append((cell.cell_contents, depth + 1))
                    except ValueError:
                        continue
            if not all(_readable(timer) for timer in found):
                self._unreadable(entity_id)
                return None
        except Exception:  # noqa: BLE001 - Home Assistant's insides can change; the run is still timed
            self._unreadable(entity_id)
            return None
        return found

    def _unreadable(self, entity_id: str) -> None:
        if not self.warned:
            self.warned = True
            LOGGER.warning(
                "Latency Sentinel could not read when Home Assistant meant the clock trigger of %s to run, "
                "so how late it ran is shown as \"at most\". Home Assistant may have changed how it keeps "
                "its timers. Please report this at %s with your Home Assistant version.",
                entity_id, ISSUES_URL,
            )

    def date_and_time(self, entity_id: str) -> bool:
        """Whether a time trigger's entity holds a date as well as a time:
        Home Assistant then hands the run the exact moment it was set for."""
        state = self.hass.states.get(entity_id)
        if state is None:
            return False
        if state.domain == "input_datetime":
            return bool(state.attributes.get("has_date"))
        return True


def _readable(timer: Any) -> bool:
    try:
        seconds, minutes, hours = timer.time_match_expression
        return isinstance(timer.microsecond, int) and all(isinstance(part, list) for part in (seconds, minutes, hours))
    except (AttributeError, TypeError, ValueError):
        return False


def timer_due(timers: list[Any], fired: datetime) -> datetime | None:
    """The latest moment at or before `fired` that one of the timers was set
    for, with the point into the second Home Assistant chose for it."""
    best: datetime | None = None
    for timer in timers:
        seconds, minutes, hours = (set(part) for part in timer.time_match_expression)
        moment = (dt_util.as_local(fired) if timer.local else dt_util.as_utc(fired)).replace(
            microsecond=timer.microsecond
        )
        if moment > fired:
            moment -= timedelta(seconds=1)
        for _ in range(LOOK_BACK_SECONDS + 1):
            if moment.second in seconds and moment.minute in minutes and moment.hour in hours:
                if best is None or moment > best:
                    best = moment
                break
            moment -= timedelta(seconds=1)
    return best


def clock_due(fired: datetime, at: Any) -> datetime | None:
    """For a fixed time read from the automation's own configuration: the
    latest whole second at or before `fired` it was set for, in Home
    Assistant's own time zone."""
    values = at if isinstance(at, list) else [at]
    times = []
    for value in values:
        if isinstance(value, str) and _CLOCK_TIME.match(value):
            parts = [int(part) for part in value.split(":")] + [0]
            times.append((parts[0], parts[1], parts[2]))
    moment = dt_util.as_local(fired).replace(microsecond=0)
    for _ in range(LOOK_BACK_SECONDS + 1):
        if (moment.hour, moment.minute, moment.second) in times:
            return moment
        moment -= timedelta(seconds=1)
    return None
