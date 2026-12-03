# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/fixtures/custom_components/slow_one/__init__.py, Version: 0.0.1 (2026-12-01)

"""A stand-in for a custom integration that holds the event loop, so a
test can check that the stall names it (rule CAUSE-02). It lives under a
`custom_components/<name>/` folder, as a real one does."""

import time


def hold_the_loop(seconds: float) -> None:
    """Compute for a while on the loop, as a slow integration does."""
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass
