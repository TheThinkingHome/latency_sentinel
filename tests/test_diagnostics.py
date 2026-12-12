# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_diagnostics.py, Version: 0.0.6 (2026-12-12)

"""The diagnostics download: the record, its own cost, and nothing that
identifies a household (rules STOR-02, LOOP-08)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from homeassistant.core import HomeAssistant

from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics

from .test_harness_timing import block_the_loop
from custom_components.latency_sentinel.watchdog import LOOK_SECONDS

# Long enough for the watchdog's next look to report a stall that ended.
AFTER_A_LOOK = LOOK_SECONDS + 0.05

# A stall long enough to be seen at two looks, so the watchdog times it.
SEEN_TWICE = 2 * LOOK_SECONDS + 0.1

MANIFEST = Path(__file__).parent.parent / "custom_components" / "latency_sentinel" / "manifest.json"
MANIFEST_VERSION = json.loads(MANIFEST.read_text())["version"]


async def _download(hass: HomeAssistant, entry) -> dict:
    return await async_get_config_entry_diagnostics(hass, entry)


async def test_it_carries_the_record_and_its_own_cost(hass: HomeAssistant, loaded_entry) -> None:
    await asyncio.sleep(AFTER_A_LOOK)
    block_the_loop(SEEN_TWICE)
    await asyncio.sleep(AFTER_A_LOOK)
    data = await _download(hass, loaded_entry)
    assert data["latency_sentinel_version"] == MANIFEST_VERSION
    assert set(data["home_assistant"]) == {"version", "installation_type", "arch", "python_version"}
    assert data["monitoring"]["on"] is True
    assert data["monitoring"]["stall_floor_seconds"] == 0.1
    assert data["today"]["stalls"] == 1
    assert data["today_stalls"]["listed"] == 1
    assert sum(data["since_monitoring_started"]["lateness"].values()) == data["since_monitoring_started"]["checks"]
    assert data["own_cost"]["check_on_event_loop"]["checks"] > 0
    assert data["monitoring"]["watchdog_running"] is True
    assert data["database"]["path"] == "/config/latency_sentinel/latency_sentinel.db"
    assert data["today_stalls"]["stalls"][0]["cause"]["integration"] == "unknown"
    assert data["today_stalls"]["stalls"][0]["seen_by"] in ("watchdog", "check")
    assert data["today_stalls"]["stalls"][0]["look_seconds"] == 0.1
    assert data["budget"]["budget_seconds_per_hour"] == 20
    assert data["budget"]["look_seconds"] == 0.1
    json.dumps(data)


async def test_times_are_in_utc(hass: HomeAssistant, loaded_entry) -> None:
    await hass.config.async_update(time_zone="America/Guayaquil")
    await asyncio.sleep(AFTER_A_LOOK)
    block_the_loop(SEEN_TWICE)
    await asyncio.sleep(AFTER_A_LOOK)
    data = await _download(hass, loaded_entry)
    assert data["monitoring"]["since_utc"].endswith("+00:00")
    assert data["today_stalls"]["stalls"][0]["ended_utc"].endswith("+00:00")
    assert "Guayaquil" not in json.dumps(data)


async def test_it_names_no_place_or_person(hass: HomeAssistant, loaded_entry) -> None:
    await hass.config.async_update(location_name="Hilltop Cottage", latitude=47.37, longitude=8.54)
    text = json.dumps(await _download(hass, loaded_entry))
    for private in ("Hilltop", "8.54", "latitude", "location", "hostname", "user", "config_dir"):
        assert private not in text
