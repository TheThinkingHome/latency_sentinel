# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_settings.py, Version: 0.0.2 (2026-12-03)

"""The settings screen: the Storage Write Interval, its default, its
range, and that a change takes effect at once (rule CFG-05)."""

from __future__ import annotations

import pytest
import probatio as vol
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.latency_sentinel.cause import UNKNOWN
from custom_components.latency_sentinel.const import CONF_STORAGE_WRITE_MINUTES


async def test_it_starts_at_fifteen_minutes(hass: HomeAssistant, loaded_entry) -> None:
    assert loaded_entry.runtime_data.save_minutes == 15
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    schema = result["data_schema"]({})
    assert schema[CONF_STORAGE_WRITE_MINUTES] == 15


async def test_a_new_interval_takes_effect_at_once(hass: HomeAssistant, loaded_entry) -> None:
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_STORAGE_WRITE_MINUTES: 5}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded_entry.options == {CONF_STORAGE_WRITE_MINUTES: 5}
    assert loaded_entry.runtime_data.save_minutes == 5
    assert loaded_entry.runtime_data.monitoring


@pytest.mark.parametrize("minutes", [0, 61])
async def test_it_stays_between_one_and_sixty_minutes(hass: HomeAssistant, loaded_entry, minutes: int) -> None:
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    with pytest.raises(vol.Invalid):
        await hass.config_entries.options.async_configure(result["flow_id"], {CONF_STORAGE_WRITE_MINUTES: minutes})


async def test_stalls_held_are_written_before_the_change(hass: HomeAssistant, loaded_entry) -> None:
    loaded_entry.runtime_data.record_stall(0.3, UNKNOWN)
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    await hass.config_entries.options.async_configure(result["flow_id"], {CONF_STORAGE_WRITE_MINUTES: 30})
    await hass.async_block_till_done()
    assert loaded_entry.runtime_data.today.stalls == 1
