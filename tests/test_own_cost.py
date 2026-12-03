# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_own_cost.py, Version: 0.0.1 (2026-12-01)

"""Latency Sentinel's own processor time, per hour and per minute, as a
diagnostic sensor beside the delay each check adds to the loop (rules
LOOP-08, CFG-04)."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

OWN = "sensor.latency_sentinel_own_processor_time_per_hour"


async def _the_hour_strikes(hass: HomeAssistant, watch) -> None:
    """Work out the hour's figure now, as the top of the hour would."""
    watch._work_out_own_cost()
    await hass.async_block_till_done()


async def test_no_value_before_the_first_update(hass: HomeAssistant, loaded_entry) -> None:
    state = hass.states.get(OWN)
    assert state.state == STATE_UNKNOWN
    assert state.attributes["friendly_name"] == "Latency Sentinel Own processor time per hour"
    assert state.attributes["unit_of_measurement"] == "s"


async def test_it_is_a_diagnostic_entity(hass: HomeAssistant, loaded_entry) -> None:
    assert er.async_get(hass).async_get(OWN).entity_category is EntityCategory.DIAGNOSTIC


async def test_the_figure_changes_when_the_clock_reaches_the_hour(hass: HomeAssistant, loaded_entry) -> None:
    await asyncio.sleep(0.5)
    assert hass.states.get(OWN).state == STATE_UNKNOWN
    next_hour = (dt_util.now() + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    async_fire_time_changed(hass, next_hour)
    await hass.async_block_till_done()
    assert float(hass.states.get(OWN).state) > 0


async def test_it_shows_seconds_per_hour_and_per_minute(hass: HomeAssistant, loaded_entry) -> None:
    await asyncio.sleep(1.0)
    await _the_hour_strikes(hass, loaded_entry.runtime_data)
    state = hass.states.get(OWN)
    per_hour = float(state.state)
    print(f"own processor time in the harness: {per_hour:.3f} s per hour, {state.attributes}")
    assert per_hour > 0
    assert state.attributes["seconds_per_minute"] == pytest.approx(per_hour / 60, abs=1e-3)
    assert 0 < state.attributes["delay_per_check_microseconds"] <= state.attributes["longest_delay_microseconds"]


async def test_the_figure_is_the_watch_and_the_thread_together(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.7)
    assert watch.own_processor_seconds() == pytest.approx(
        watch.cost_total_seconds + watch.watchdog.thread_cpu_seconds
    )
    assert watch.watchdog.thread_cpu_seconds > 0


async def test_the_thread_total_carries_on_across_off_and_on(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.5)
    watch.stop()
    await asyncio.sleep(0.3)
    before = watch.watchdog.thread_cpu_seconds
    assert before > 0
    watch.start()
    await asyncio.sleep(0.5)
    assert watch.watchdog.thread_cpu_seconds > before


async def test_unavailable_while_off(hass: HomeAssistant, loaded_entry) -> None:
    await asyncio.sleep(0.7)
    await _the_hour_strikes(hass, loaded_entry.runtime_data)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.latency_sentinel_monitoring"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(OWN).state == STATE_UNAVAILABLE
    assert loaded_entry.runtime_data._unsub_own_cost is None
