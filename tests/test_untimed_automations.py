# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_untimed_automations.py, Version: 0.0.8 (2026-12-19)

"""An automation written in YAML with no id leaves no trace, so its runs
cannot be timed; the Automations view names each one (rule DASH-23)."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component


async def test_automations_with_no_id_are_named(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    assert await async_setup_component(hass, "automation", {"automation": [
        {"id": "porch_light", "alias": "Porch Light", "triggers": [{"trigger": "event", "event_type": "a"}],
         "actions": []},
        {"alias": "Gate Clock", "triggers": [{"trigger": "event", "event_type": "b"}], "actions": []},
        {"alias": "Car Record", "triggers": [{"trigger": "event", "event_type": "c"}], "actions": []},
    ]})
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "latency_sentinel/automations", "period": "today"})
    reply = await client.receive_json()
    assert reply["success"], reply
    assert reply["result"]["untimed"] == ["Car Record", "Gate Clock"]


async def test_no_note_when_every_automation_has_an_id(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    assert await async_setup_component(hass, "automation", {"automation": [
        {"id": "porch_light", "alias": "Porch Light", "triggers": [{"trigger": "event", "event_type": "a"}],
         "actions": []},
    ]})
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "latency_sentinel/automations", "period": "today"})
    reply = await client.receive_json()
    assert reply["result"]["untimed"] == []
