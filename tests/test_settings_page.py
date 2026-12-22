# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_settings_page.py, Version: 0.0.9 (2026-12-22)

"""The dashboard's Settings page: Configure's settings under headings,
with Configure's words, saved through the settings screen with only
the changes, every other setting kept, and a refusal said in words
(rule DASH-22)."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from custom_components.latency_sentinel import announcements
from custom_components.latency_sentinel.const import (
    CONF_BUDGET_SECONDS,
    CONF_FULL_DETAIL,
    CONF_STORAGE_WRITE_MINUTES,
    DEFAULT_BUDGET_SECONDS,
    DEFAULT_STORAGE_WRITE_MINUTES,
)


async def _ask(hass: HomeAssistant, hass_ws_client, message: dict) -> dict:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(message)
    return await client.receive_json()


async def test_the_page_has_configures_settings_and_words(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    reply = await _ask(hass, hass_ws_client, {"type": "latency_sentinel/settings", "language": "en"})
    assert reply["success"], reply
    headings = reply["result"]["headings"]
    assert [h["title"] for h in headings] == ["Storage", "Processor Budget", "Alert Floors"]
    # The four deltas, Configure's sliders as numbers in seconds (rule CFG-08).
    floors = {f["id"]: f for f in headings[2]["fields"]}
    assert list(floors) == ["automation_delta_low", "automation_delta_high", "device_delta_low", "device_delta_high"]
    assert (floors["automation_delta_low"]["value"], floors["automation_delta_low"]["step"], floors["automation_delta_low"]["unit"]) == (0.5, 0.1, "s")
    assert floors["device_delta_high"]["name"] == "Devices Delta High (Slow-Device Grace, Seconds)"
    assert [f["id"] for f in headings[1]["fields"]] == [CONF_BUDGET_SECONDS, CONF_FULL_DETAIL, "stall_outline"]
    fields = {f["id"]: f for h in headings for f in h["fields"]}
    assert list(fields) == [CONF_STORAGE_WRITE_MINUTES, CONF_BUDGET_SECONDS, CONF_FULL_DETAIL, "stall_outline",
                            "automation_delta_low", "automation_delta_high", "device_delta_low", "device_delta_high"]
    assert fields["stall_outline"]["kind"] == "switch"
    assert fields["stall_outline"]["value"] is True
    assert fields["stall_outline"]["name"] == "Stall Outline"
    assert fields[CONF_STORAGE_WRITE_MINUTES]["name"] == "Storage Write Interval"
    assert fields[CONF_STORAGE_WRITE_MINUTES]["help"].startswith("How long new stalls are held in memory")
    assert fields[CONF_STORAGE_WRITE_MINUTES]["value"] == DEFAULT_STORAGE_WRITE_MINUTES
    assert (fields[CONF_BUDGET_SECONDS]["min"], fields[CONF_BUDGET_SECONDS]["max"]) == (5, 120)
    assert fields[CONF_BUDGET_SECONDS]["value"] == DEFAULT_BUDGET_SECONDS
    choices = fields[CONF_FULL_DETAIL]["choices"]
    # Each choice by the name Configure gives it, never its key.
    assert all(choice["name"] != choice["value"] for choice in choices), choices
    assert [c["value"] for c in choices] == ["stalls", "automations", "outline"]
    # The stall outline starts unticked (rule BUD-03).
    assert sorted(fields[CONF_FULL_DETAIL]["value"]) == ["automations", "stalls"]


async def test_a_change_is_saved_through_configure_and_the_rest_kept(
    hass: HomeAssistant, loaded_entry, hass_ws_client
) -> None:
    """Only the budget is sent; the storage interval, what is kept at
    full detail and the alerts stay as they were, and the running watch
    takes the change, as one in Configure does, with the dashboard left
    open."""
    asked = announcements.defaults()
    asked["on"] = True
    await _ask(hass, hass_ws_client, {"type": "latency_sentinel/announcements/save", "settings": asked})
    await hass.async_block_till_done()
    before = dict(loaded_entry.options)
    watch = loaded_entry.runtime_data
    reply = await _ask(hass, hass_ws_client, {"type": "latency_sentinel/settings/save",
                                               "changes": {CONF_BUDGET_SECONDS: 40}})
    await hass.async_block_till_done()
    assert reply["success"] and reply["result"]["saved"] is True, reply
    # The reply is the page as saved, so it is not asked for again.
    fields = {f["id"]: f for h in reply["result"]["page"]["headings"] for f in h["fields"]}
    assert fields[CONF_BUDGET_SECONDS]["value"] == 40
    assert loaded_entry.options[CONF_BUDGET_SECONDS] == 40
    assert loaded_entry.options[CONF_STORAGE_WRITE_MINUTES] == before.get(CONF_STORAGE_WRITE_MINUTES, DEFAULT_STORAGE_WRITE_MINUTES)
    assert loaded_entry.options[announcements.CONF_ANNOUNCEMENTS]["on"] is True
    assert loaded_entry.runtime_data is watch and watch.budget.seconds_per_hour_allowed == 40


async def test_a_refused_value_saves_nothing_and_says_why(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    before = dict(loaded_entry.options)
    reply = await _ask(hass, hass_ws_client, {"type": "latency_sentinel/settings/save",
                                               "changes": {CONF_STORAGE_WRITE_MINUTES: 500}})
    await hass.async_block_till_done()
    assert reply["success"], reply
    assert reply["result"] == {"saved": False, "error": "A setting has a value that is not allowed, so nothing was saved."}
    assert dict(loaded_entry.options) == before
    assert not hass.config_entries.options.async_progress()


async def test_a_name_not_on_the_page_is_ignored(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    before = dict(loaded_entry.options)
    reply = await _ask(hass, hass_ws_client, {"type": "latency_sentinel/settings/save",
                                               "changes": {"something_else": 1}})
    await hass.async_block_till_done()
    assert reply["result"]["saved"] is True
    assert "something_else" not in loaded_entry.options
    assert {k: v for k, v in loaded_entry.options.items() if k in before} == before
