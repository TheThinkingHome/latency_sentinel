# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_switch.py, Version: 0.0.1 (2026-12-01)

"""The Monitoring switch: on at install, kept across a restart, and
switched only by an administrator or an automation (rules CFG-01,
CFG-02, LOOP-06)."""

from __future__ import annotations

import pytest
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import Unauthorized
from pytest_homeassistant_custom_component.common import MockConfigEntry, mock_restore_cache

from custom_components.latency_sentinel.const import DOMAIN, NAME

SWITCH = "switch.latency_sentinel_monitoring"


async def _turn(hass: HomeAssistant, service: str, context: Context | None = None) -> None:
    await hass.services.async_call("switch", service, {"entity_id": SWITCH}, blocking=True, context=context)


async def test_it_is_on_at_first_install_and_named_under_the_device(hass: HomeAssistant, loaded_entry) -> None:
    state = hass.states.get(SWITCH)
    assert state.state == STATE_ON
    assert state.attributes["friendly_name"] == "Latency Sentinel Monitoring"
    assert loaded_entry.runtime_data.monitoring


async def test_an_automation_can_switch_it_off_and_on(hass: HomeAssistant, loaded_entry) -> None:
    await _turn(hass, "turn_off")
    assert hass.states.get(SWITCH).state == STATE_OFF
    assert not loaded_entry.runtime_data.monitoring
    await _turn(hass, "turn_on")
    assert hass.states.get(SWITCH).state == STATE_ON
    assert loaded_entry.runtime_data.monitoring


async def test_an_administrator_can_switch_it(hass: HomeAssistant, loaded_entry, hass_admin_user) -> None:
    await _turn(hass, "turn_off", Context(user_id=hass_admin_user.id))
    assert hass.states.get(SWITCH).state == STATE_OFF


async def test_a_person_who_is_not_an_administrator_is_refused(
    hass: HomeAssistant, loaded_entry, hass_read_only_user
) -> None:
    with pytest.raises(Unauthorized):
        await _turn(hass, "turn_off", Context(user_id=hass_read_only_user.id))
    assert hass.states.get(SWITCH).state == STATE_ON
    assert loaded_entry.runtime_data.monitoring


async def test_off_stays_off_across_a_restart(hass: HomeAssistant, quick_checks) -> None:
    mock_restore_cache(hass, [State(SWITCH, STATE_OFF)])
    entry = MockConfigEntry(domain=DOMAIN, title=NAME)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == STATE_OFF
    assert not entry.runtime_data.monitoring
    await hass.config_entries.async_unload(entry.entry_id)


async def test_on_stays_on_across_a_restart(hass: HomeAssistant, quick_checks) -> None:
    mock_restore_cache(hass, [State(SWITCH, STATE_ON)])
    entry = MockConfigEntry(domain=DOMAIN, title=NAME)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == STATE_ON
    await hass.config_entries.async_unload(entry.entry_id)
