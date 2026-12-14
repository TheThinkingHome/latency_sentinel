# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_settings.py, Version: 0.0.7 (2026-12-14)

"""The settings screen: the Storage Write Interval, the Processor Time
Budget and Keep at Full Detail, their defaults, their ranges, and that a
change takes effect at once (rules CFG-05, BUD-01, BUD-03)."""

from __future__ import annotations

import pytest
import probatio as vol
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.latency_sentinel.cause import UNKNOWN
from custom_components.latency_sentinel.const import (
    CONF_BUDGET_SECONDS,
    CONF_FULL_DETAIL,
    CONF_STORAGE_WRITE_MINUTES,
)


async def test_it_starts_at_five_minutes(hass: HomeAssistant, loaded_entry) -> None:
    assert loaded_entry.runtime_data.save_minutes == 5
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    schema = result["data_schema"]({})
    assert schema[CONF_STORAGE_WRITE_MINUTES] == 5


async def test_a_new_interval_takes_effect_at_once(hass: HomeAssistant, loaded_entry) -> None:
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_STORAGE_WRITE_MINUTES: 12}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded_entry.options[CONF_STORAGE_WRITE_MINUTES] == 12
    assert loaded_entry.runtime_data.save_minutes == 12
    assert loaded_entry.runtime_data.monitoring


@pytest.mark.parametrize("minutes", [0, 21])
async def test_it_stays_between_one_and_twenty_minutes(hass: HomeAssistant, loaded_entry, minutes: int) -> None:
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    with pytest.raises(vol.Invalid):
        await hass.config_entries.options.async_configure(result["flow_id"], {CONF_STORAGE_WRITE_MINUTES: minutes})


async def test_stalls_held_are_written_before_the_change(hass: HomeAssistant, loaded_entry) -> None:
    loaded_entry.runtime_data.record_stall(0.3, UNKNOWN)
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    await hass.config_entries.options.async_configure(result["flow_id"], {CONF_STORAGE_WRITE_MINUTES: 10})
    await hass.async_block_till_done()
    assert loaded_entry.runtime_data.today.stalls == 1


async def test_the_budget_starts_at_twenty_with_both_kept_at_full_detail(
    hass: HomeAssistant, loaded_entry
) -> None:
    budget = loaded_entry.runtime_data.budget
    assert budget.seconds_per_hour_allowed == 20
    assert sorted(budget.full_detail) == ["automations", "stalls"]
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    schema = result["data_schema"]({})
    assert schema[CONF_BUDGET_SECONDS] == 20
    assert sorted(schema[CONF_FULL_DETAIL]) == ["automations", "stalls"]


async def test_a_new_budget_and_checklist_take_effect_at_once(hass: HomeAssistant, loaded_entry) -> None:
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_STORAGE_WRITE_MINUTES: 5, CONF_BUDGET_SECONDS: 40, CONF_FULL_DETAIL: ["automations"]},
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    budget = loaded_entry.runtime_data.budget
    assert budget.seconds_per_hour_allowed == 40
    assert budget.full_detail == ["automations"]
    # Stalls are not ticked, so they give way first, after the lighter
    # watch on the recorder and the workers (rule BUD-09).
    assert [rung.kind for rung in budget.rungs[:3]] == ["watching", "stalls", "stalls"]
    assert loaded_entry.runtime_data.monitoring


@pytest.mark.parametrize("seconds", [4, 121])
async def test_the_budget_stays_between_five_and_a_hundred_and_twenty(
    hass: HomeAssistant, loaded_entry, seconds: int
) -> None:
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    with pytest.raises(vol.Invalid):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_STORAGE_WRITE_MINUTES: 5, CONF_BUDGET_SECONDS: seconds}
        )
