# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_sensor.py, Version: 0.0.3 (2026-12-04)

"""The two sensors: today's worst stall and the last one, quiet until a
stall, unavailable while monitoring is off (rules CFG-01, CFG-03)."""

from __future__ import annotations

import asyncio

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant

from .test_harness_timing import block_the_loop
from custom_components.latency_sentinel.watchdog import LOOK_SECONDS

WORST = "sensor.latency_sentinel_worst_stall_today"
LAST = "sensor.latency_sentinel_last_stall"

# Long enough for the watchdog's next look to report a stall that ended.
AFTER_A_LOOK = LOOK_SECONDS + 0.05

# A stall long enough to be seen at two looks, so the watchdog times it.
SEEN_TWICE = 2 * LOOK_SECONDS + 0.1


async def test_before_a_stall_worst_is_zero_and_last_has_no_value(hass: HomeAssistant, loaded_entry) -> None:
    worst = hass.states.get(WORST)
    assert worst.state == "0.0"
    assert worst.attributes["unit_of_measurement"] == "s"
    assert worst.attributes["friendly_name"] == "Latency Sentinel Worst stall today"
    assert hass.states.get(LAST).state == STATE_UNKNOWN
    assert hass.states.get(LAST).attributes["friendly_name"] == "Latency Sentinel Last stall"


async def test_a_stall_shows_on_both(hass: HomeAssistant, loaded_entry) -> None:
    await asyncio.sleep(AFTER_A_LOOK)
    block_the_loop(SEEN_TWICE)
    await asyncio.sleep(AFTER_A_LOOK)
    await hass.async_block_till_done()
    stall = loaded_entry.runtime_data.last_stall
    assert float(hass.states.get(WORST).state) == round(stall.seconds, 3)
    assert hass.states.get(LAST).state == stall.ended.isoformat(timespec="seconds")


async def test_quiet_checks_do_not_rewrite_the_sensors(hass: HomeAssistant, loaded_entry) -> None:
    before = hass.states.get(WORST).last_updated
    await asyncio.sleep(0.5)
    assert hass.states.get(WORST).last_updated == before


async def test_both_are_unavailable_while_monitoring_is_off(hass: HomeAssistant, loaded_entry) -> None:
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.latency_sentinel_monitoring"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(WORST).state == STATE_UNAVAILABLE
    assert hass.states.get(LAST).state == STATE_UNAVAILABLE
