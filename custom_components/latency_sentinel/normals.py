# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/normals.py, Version: 1.5.1 (2026-12-29)

"""Each device's and each automation's own normal, and its alert floor
(rule NOTE-04).

Worked out once after midnight from yesterday's times, or from the last
seven days for a device or an automation with fewer than FEWEST_TIMES
yesterday, so a change that makes a house faster is learned the next
day. The method is Device Sentinel's Log-Normal Percentile, read on
single times instead of daily longest gaps: it works on the logarithm of
each time, sets aside every time more than CLIP_DEVIATIONS spreads above
or below the average, and repeats until nothing more is set aside. The
spread never falls below CLIP_SPREAD_FLOOR, so a very steady device is
not given an alert floor a hair above its usual time.

The alert floor is the longest time kept and a grace on top, as Device
Sentinel's freeze window is a device's rhythm and a grace: the grace comes from a curve through two deltas, the grace a
fast one gets and the grace a slow one gets, so a run of a hundredth of
a second and a run of fourteen seconds are each given a fair margin. A
set amount, or a share, is right at one end and wrong at the other. The
person moves the floor by a percentage of itself, the same for every
device or automation of a kind. However far it is lowered, no alert
floor falls below the shortest time kept or below GLOBAL_FLOOR.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable
from dataclasses import dataclass, replace

# Device Sentinel's figures, from its Log-Normal Percentile.
CLIP_DEVIATIONS = 2.5
CLIP_SPREAD_FLOOR = 0.15
# Fewer times than this yesterday and the last seven days are read; fewer
# than this in seven days and there is no normal yet, so no alert.
FEWEST_TIMES = 10
DAYS_WHEN_FEW = 7
# Nothing shorter is told as an alert, whatever the percentage.
GLOBAL_FLOOR = 0.2
# The deltas when none are given: Latency Sentinel's defaults for a
# device (rule CFG-08).
DEFAULT_DELTAS = (0.3, 5.0)
DEFAULT_REFERENCES = (0.1, 10.0)
# The learned kinds, and what each is worked out from.
LEARNED_KINDS = ("device_latency", "combined_latency", "automations_delayed")


@dataclass(frozen=True, slots=True)
class Normal:
    """One device's or automation's normal, in seconds."""

    typical: float
    floor: float
    low: float
    high: float
    times: int
    set_aside: int
    # The shortest and longest of yesterday's times among those kept, or
    # None when it had none, as one read from its week can have.
    yesterday: tuple[float, float] | None = None

    def alert_floor(self, percent: float) -> float:
        """The alert floor moved by `percent` of itself, never below the
        shortest time kept or GLOBAL_FLOOR."""
        return max(self.floor * (1 + percent / 100), self.low, GLOBAL_FLOOR)

    def as_dict(self) -> dict[str, float | int]:
        return {
            "typical": round(self.typical, 3),
            "floor": round(self.floor, 3),
            "low": round(self.low, 3),
            "high": round(self.high, 3),
            "times": self.times,
            "set_aside": self.set_aside,
        }


def _spread(values: list[float]) -> float:
    count = len(values)
    mean = math.fsum(values) / count
    return math.sqrt(math.fsum((value - mean) ** 2 for value in values) / count)


def grace(longest: float, deltas: tuple[float, float], references: tuple[float, float]) -> float:
    """The grace for a longest normal time, in seconds: a * longest ** p,
    with a and p solved so the curve passes through delta-low at the fast
    reference and delta-high at the slow one, then held between the two
    deltas, as Device Sentinel's freeze grace is (rule NOTE-04)."""
    low, high = deltas
    fast, slow = references
    if low <= 0 or high <= low or fast <= 0 or slow <= fast:
        return max(low, 0.0)
    power = math.log(high / low) / math.log(slow / fast)
    scale = low / fast ** power
    return min(high, max(low, scale * max(longest, 0.0) ** power))


def fit(
    times: Iterable[float], deltas: tuple[float, float] = DEFAULT_DELTAS,
    references: tuple[float, float] = DEFAULT_REFERENCES,
) -> Normal | None:
    """The normal of a run of times in seconds, or None below FEWEST_TIMES
    usable ones. A time that is not a positive finite number is not read."""
    usable = [
        float(value) for value in times
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0
    ]
    if len(usable) < FEWEST_TIMES:
        return None
    logs = [math.log(value) for value in usable]
    kept = logs
    for _ in range(len(logs)):
        mean = statistics.fmean(kept)
        spread = max(_spread(kept), CLIP_SPREAD_FLOOR)
        survivors = [value for value in kept if mean - CLIP_DEVIATIONS * spread <= value <= mean + CLIP_DEVIATIONS * spread]
        if len(survivors) == len(kept) or not survivors:
            break
        kept = survivors
    mean = statistics.fmean(kept)
    # The times themselves, not their logarithms back again.
    lowest, highest = min(kept), max(kept)
    kept_times = [value for value, log in zip(usable, logs, strict=True) if lowest <= log <= highest]
    longest = max(kept_times)
    floor = longest + grace(longest, deltas, references)
    if not math.isfinite(floor):
        return None
    return Normal(
        typical=math.exp(mean),
        floor=floor,
        low=min(kept_times),
        high=longest,
        times=len(usable),
        set_aside=len(usable) - len(kept),
    )


def without_presses(times: list[tuple[float, bool]]) -> list[float]:
    """The times of a device's answers, each with whether it came late
    enough to be someone at the switch instead (rule LOOP-17). Those are
    left out, or one press would teach that a fan may take 41 seconds. A
    device that answers late half the time or more is a slow one, and
    keeps them all (rule NOTE-04)."""
    late = sum(1 for _seconds, is_late in times if is_late)
    if late * 2 >= len(times):
        return [seconds for seconds, _is_late in times]
    return [seconds for seconds, is_late in times if not is_late]


def fit_all(
    yesterday: dict[str, list[float]], week: dict[str, list[float]],
    deltas: tuple[float, float] = DEFAULT_DELTAS, references: tuple[float, float] = DEFAULT_REFERENCES,
) -> dict[str, Normal]:
    """Each one's normal: from yesterday's times, or from the week's where
    yesterday had fewer than FEWEST_TIMES."""
    found: dict[str, Normal] = {}
    for key in set(yesterday) | set(week):
        times = yesterday.get(key, [])
        if len(times) < FEWEST_TIMES:
            times = week.get(key, [])
        normal = fit(times, deltas, references)
        if normal is not None:
            kept = [seconds for seconds in yesterday.get(key, []) if normal.low <= seconds <= normal.high]
            found[key] = replace(normal, yesterday=(min(kept), max(kept))) if kept else normal
    return found

