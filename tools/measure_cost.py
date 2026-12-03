# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tools/measure_cost.py, Version: 0.0.1 (2026-12-01)

"""Measure the check's and the watchdog's own cost on this machine.

The test harness runs the event loop in debug mode, which records a
stack trace for each scheduled call and makes the check look several
times dearer than it is. This runs the check on a plain asyncio loop,
debug off, as Home Assistant runs it, and prints the cost both ways so
the difference is visible (rules REL-05, LOOP-08).

    python3 tools/measure_cost.py [SECONDS] [INTERVAL]

Run it with a harness's Python from the repository's top folder. The
defaults are 30 seconds with one check a second, as installed. The
whole process's processor time per second is printed too, since a
thread's cost is mostly the waking, which the figures inside it do not
see. The number for a real house comes from the
diagnostics download, never from here.
"""

from __future__ import annotations

import asyncio
import pathlib
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from homeassistant.core import CoreState  # noqa: E402

from custom_components.latency_sentinel import loop_watch  # noqa: E402
from custom_components.latency_sentinel.loop_watch import LoopWatch  # noqa: E402


async def measure(debug: bool, seconds: float, interval: float) -> dict:
    """Run the check on this loop for a while and return its cost."""
    loop = asyncio.get_running_loop()
    loop.set_debug(debug)
    hass = SimpleNamespace(loop=loop, state=CoreState.running)
    # A planted stall is not part of this measure; nothing is sent on.
    loop_watch.async_dispatcher_send = lambda *args: None
    watch = LoopWatch(hass)  # type: ignore[arg-type]
    watch.interval = interval
    watch._start_today_if_new_day()
    watch._due = loop.time() + interval
    watch._handle = loop.call_at(watch._due, watch._check)
    watch.watchdog.start()
    started = time.process_time()
    await asyncio.sleep(seconds)
    spent = time.process_time() - started
    watch.watchdog.stop()
    watch._handle.cancel()
    await asyncio.sleep(0.2)
    return {
        "whole_process_milliseconds_per_second": round(spent * 1e3 / seconds, 3),
        **watch.cost(),
    }


def main() -> int:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0
    interval = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
    for debug in (False, True):
        cost = asyncio.run(measure(debug, seconds, interval))
        label = "as Home Assistant runs it" if not debug else "in debug mode, as the harness runs it"
        print(f"{label}: {cost}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
