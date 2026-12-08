# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tools/panel_checks/capture_test_house.py, Version: 0.0.5 (2026-12-08)

"""Capture the dashboard's replies from a made-up test house.

Kept here rather than under tests/, so the suite never collects it.
Copy it into tests/, run it with pytest, and delete the copy; it writes
payloads.json beside the checks. Every name in it is an integration's
own or one made up here, so the file carries nothing from a real house
(rule CODE-13).

The houses:
- full: stalls of every kind and length, two while starting, a run two
  stalls fell in, and three things that happened.
- empty: a day with nothing yet, and the own cost still measuring.
- paused: the full house with automation timing paused by the budget.
- off: Monitoring switched off.
"""

import json
from datetime import timedelta
from pathlib import Path

from homeassistant.core import CoreState, HomeAssistant

from custom_components.latency_sentinel import events
from custom_components.latency_sentinel.automations import AutomationRun
from custom_components.latency_sentinel.cause import ANOTHER_THREAD, UNKNOWN, Cause, memory_cleared
from custom_components.latency_sentinel.const import AUTOMATIONS_PAUSED

# Run from tests/, so the repository root is one level up.
OUT = Path(__file__).resolve().parents[1] / "tools" / "panel_checks" / "payloads.json"


def _cause(domain: str, library: str | None = None) -> Cause:
    return Cause(domain, library, (f"{domain}/__init__.py:10 update",), 3)


async def _ask(client, kind: str) -> dict:
    await client.send_json_auto_id({"type": f"latency_sentinel/{kind}"})
    reply = await client.receive_json()
    assert reply["success"], reply
    return reply["result"]


async def _replies(hass: HomeAssistant, hass_ws_client) -> dict:
    client = await hass_ws_client(hass)
    return {"status": await _ask(client, "status"), "today": await _ask(client, "today")}


def _fill(hass: HomeAssistant, watch) -> None:
    """Stalls of every kind and length, two while starting, a run, and
    three things that happened."""
    hass.set_state(CoreState.starting)
    watch.record_stall(0.62, _cause("zha", "zigpy"))
    watch.record_stall(0.21, _cause("automation", "jinja2"))
    hass.set_state(CoreState.running)
    for seconds, cause in (
        (0.21, _cause("hue", "aiohue")),
        (0.35, _cause("hue", "aiohue")),
        (0.49, _cause("usgs_earthquakes_feed", "geojson")),
        (0.50, _cause("usgs_earthquakes_feed", "geojson")),
        (0.996, _cause("usgs_earthquakes_feed", "geojson")),
        (1.42, _cause("usgs_earthquakes_feed", "geojson")),
        (0.71, memory_cleared(0.71, 2)),
        (0.30, Cause("homeassistant", None, ("core.py:900 _run",), 2)),
        (0.25, ANOTHER_THREAD),
        (0.22, UNKNOWN),
    ):
        watch.record_stall(seconds, cause)
    # A run the last two hue stalls fell in, as the automation watch keeps it.
    hue = [stall for stall in watch.today_stalls if stall.cause.integration == "hue"]
    started = hue[0].ended - timedelta(seconds=1)
    run = AutomationRun(
        "automation.porch_lights", "Porch lights", started, 0.0, 0.0, 30.0, 0.0, 30.0, None, delayed_by=["hue"]
    )
    watch.automations.unwritten.append(run)
    log = watch.happenings
    log.note(events.UPDATED, "homeassistant", "2026.11.3 to 2026.12.0", at=hue[0].ended - timedelta(seconds=30))
    log.note(events.RELOADED, "automation", "reload", at=hue[1].ended + timedelta(milliseconds=1))
    log.note(events.FAILED, "zha", "setup_retry")
    watch.processor_seconds_per_hour = 5.6
    watch.budget.measured_per_hour = 5.6
    watch.budget.measured_seconds = 900


async def test_capture(hass: HomeAssistant, loaded_entry, hass_ws_client):
    await hass.config.async_set_time_zone("America/Guayaquil")
    watch = loaded_entry.runtime_data
    payloads = {"empty": await _replies(hass, hass_ws_client)}
    _fill(hass, watch)
    payloads["full"] = await _replies(hass, hass_ws_client)
    watch.automations.set_mode(AUTOMATIONS_PAUSED)
    payloads["paused"] = await _replies(hass, hass_ws_client)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.latency_sentinel_monitoring"}, blocking=True
    )
    payloads["off"] = await _replies(hass, hass_ws_client)
    OUT.write_text(json.dumps(payloads, indent=1) + "\n")
