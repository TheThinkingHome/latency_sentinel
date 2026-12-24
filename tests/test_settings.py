# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_settings.py, Version: 0.1.0 (2026-12-24)

"""The settings screen: the Storage Write Interval, the Processor Time
Budget and Keep at Full Detail, their defaults, their ranges, and that a
change takes effect at once in the running watch, with nothing set up
again and the dashboard left open (rules CFG-05, BUD-01, BUD-03,
BUD-10)."""

from __future__ import annotations

from unittest.mock import patch

import pytest
import probatio as vol
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.latency_sentinel.budget import HAPPENED_SETTINGS
from custom_components.latency_sentinel.cause import UNKNOWN
from custom_components.latency_sentinel.const import (
    CONF_BUDGET_SECONDS,
    CONF_FULL_DETAIL,
    CONF_STORAGE_WRITE_MINUTES,
)

# These tests say which stalls there were; the machine adds none of its own.
pytestmark = pytest.mark.usefixtures("only_told_stalls")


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
    # watch on the recorder and the workers (rule BUD-09) and the stall
    # outline (rule BUD-11).
    assert [rung.kind for rung in budget.rungs[:5]] == ["watching", "outline", "outline", "stalls", "stalls"]
    assert loaded_entry.runtime_data.monitoring


async def test_switching_the_outline_off_takes_effect_at_once(hass: HomeAssistant, loaded_entry) -> None:
    """Off, no step is timed or sampled and the ladder has no outline
    steps; on again, each step is timed (rules CFG-07, BUD-11)."""
    from custom_components.latency_sentinel.const import CONF_STALL_OUTLINE  # noqa: PLC0415

    watch = loaded_entry.runtime_data
    assert watch.steps.installed
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_STORAGE_WRITE_MINUTES: 5, CONF_BUDGET_SECONDS: 20, CONF_STALL_OUTLINE: False}
    )
    await hass.async_block_till_done()
    assert loaded_entry.options[CONF_STALL_OUTLINE] is False
    assert watch.outline_mode == "off"
    assert not watch.steps.installed
    assert not watch.watchdog.sampling
    assert "outline" not in [rung.kind for rung in watch.budget.rungs]
    watch._stall_ended(0.3, [])
    assert watch.today_stalls[-1].outline is None
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_STORAGE_WRITE_MINUTES: 5, CONF_BUDGET_SECONDS: 20, CONF_STALL_OUTLINE: True}
    )
    await hass.async_block_till_done()
    assert watch.outline_mode == "timed"
    assert watch.steps.installed


@pytest.mark.parametrize("seconds", [4, 121])
async def test_the_budget_stays_between_five_and_a_hundred_and_twenty(
    hass: HomeAssistant, loaded_entry, seconds: int
) -> None:
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    with pytest.raises(vol.Invalid):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_STORAGE_WRITE_MINUTES: 5, CONF_BUDGET_SECONDS: seconds}
        )


async def _configure(hass: HomeAssistant, entry, changes: dict) -> None:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    asked = {CONF_STORAGE_WRITE_MINUTES: entry.options.get(CONF_STORAGE_WRITE_MINUTES, 5), **changes}
    await hass.config_entries.options.async_configure(result["flow_id"], asked)
    await hass.async_block_till_done()


async def test_a_change_keeps_it_running_and_the_dashboard_open(hass: HomeAssistant, loaded_entry) -> None:
    """The same watch takes the change: the day is not read back and
    the sidebar page is never taken down, so a person saving from the
    Settings page stays on it."""
    watch = loaded_entry.runtime_data
    with patch("homeassistant.components.frontend.async_remove_panel") as removed:
        await _configure(hass, loaded_entry, {CONF_STORAGE_WRITE_MINUTES: 12, CONF_BUDGET_SECONDS: 40})
    removed.assert_not_called()
    assert loaded_entry.runtime_data is watch and watch.monitoring
    assert hass.data["frontend_panels"].get("latency-sentinel") is not None
    assert watch.save_minutes == 12 and watch.budget.seconds_per_hour_allowed == 40


async def test_a_new_interval_starts_a_new_write_timer(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    before = watch._unsub_save
    await _configure(hass, loaded_entry, {CONF_STORAGE_WRITE_MINUTES: 12})
    assert watch._unsub_save is not None and watch._unsub_save is not before


async def test_a_new_interval_while_monitoring_is_off_waits_for_it(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.latency_sentinel_monitoring"}, blocking=True)
    await _configure(hass, loaded_entry, {CONF_STORAGE_WRITE_MINUTES: 12})
    assert watch._unsub_save is None and watch.save_minutes == 12
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.latency_sentinel_monitoring"}, blocking=True)
    assert watch._unsub_save is not None


async def test_a_new_budget_keeps_the_step_it_stands_on(hass: HomeAssistant, loaded_entry) -> None:
    budget = loaded_entry.runtime_data.budget
    budget.level = 2
    budget.apply()
    await _configure(hass, loaded_entry, {CONF_BUDGET_SECONDS: 60})
    assert budget.level == 2 and budget.seconds_per_hour_allowed == 60


async def test_a_new_choice_of_full_detail_goes_back_to_full_detail(hass: HomeAssistant, loaded_entry) -> None:
    """The ladder is new, so the old step no longer means the same: back
    to full detail, said in the day's steps, measured again from there."""
    budget = loaded_entry.runtime_data.budget
    budget.level = 2
    budget.apply()
    await _configure(hass, loaded_entry, {CONF_FULL_DETAIL: ["automations"]})
    assert budget.level == 0
    assert budget.steps_today[-1].happened == HAPPENED_SETTINGS and budget.steps_today[-1].level == 0
    assert loaded_entry.runtime_data.watchdog.look_seconds is None


async def test_the_deltas_start_at_their_defaults_and_a_change_works_the_floors_out_again(
    hass: HomeAssistant, loaded_entry
) -> None:
    """The four deltas are sliders on Configure, at Latency Sentinel's
    defaults; a change reaches the running watch and the alert floors are
    worked out again with it (rule CFG-08)."""
    from custom_components.latency_sentinel.const import (
        AUTOMATION_REFERENCES,
        CONF_AUTOMATION_DELTA_HIGH,
        CONF_AUTOMATION_DELTA_LOW,
        CONF_DEVICE_DELTA_LOW,
        DEVICE_REFERENCES,
    )

    watch = loaded_entry.runtime_data
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    schema = result["data_schema"]({})
    assert (schema[CONF_AUTOMATION_DELTA_LOW], schema[CONF_AUTOMATION_DELTA_HIGH], schema[CONF_DEVICE_DELTA_LOW]) == (0.5, 30.0, 0.3)
    assert watch.alert_curves()["automations_delayed"] == ((0.5, 30.0), AUTOMATION_REFERENCES)
    assert watch.alert_curves()["combined_latency"] == ((0.3, 5.0), DEVICE_REFERENCES)
    with patch.object(watch.database, "async_normals", wraps=watch.database.async_normals) as learned:
        await _configure(hass, loaded_entry, {CONF_AUTOMATION_DELTA_LOW: 1.0, CONF_AUTOMATION_DELTA_HIGH: 60.0})
        await hass.async_block_till_done()
    assert loaded_entry.options[CONF_AUTOMATION_DELTA_LOW] == 1.0
    assert watch.alert_curves()["automations_delayed"] == ((1.0, 60.0), AUTOMATION_REFERENCES)
    assert learned.call_args.args[1]["automations_delayed"] == ((1.0, 60.0), AUTOMATION_REFERENCES)
    # Out of range is refused, as every slider is.
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    with pytest.raises(vol.Invalid):
        await hass.config_entries.options.async_configure(result["flow_id"], {CONF_AUTOMATION_DELTA_LOW: 5.0})
