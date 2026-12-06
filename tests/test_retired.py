# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_retired.py, Version: 0.0.3 (2026-12-06)

"""A renamed sensor's old entity and its long-term statistics are cleared
away at start-up, and nothing that exists again under the old name is
touched (rule CFG-06)."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.latency_sentinel.const import DOMAIN, NAME

OLD = "sensor.latency_sentinel_late_automations_today"


@pytest.fixture
def recorder_stand_in(hass: HomeAssistant, monkeypatch) -> list[list[str]]:
    """The recorder, as far as clearing statistics goes: it holds
    statistics for the old sensor, and records what it is asked to
    clear."""
    from homeassistant.components.recorder import statistics

    import homeassistant.components.recorder as recorder

    cleared: list[list[str]] = []

    class Instance:
        def async_clear_statistics(self, statistic_ids: list[str]) -> None:
            cleared.append(statistic_ids)

    async def list_statistic_ids(hass: HomeAssistant, statistic_ids: set[str] | None = None, **_kw) -> list[dict]:
        return [{"statistic_id": found} for found in sorted(statistic_ids or ()) if found == OLD]

    monkeypatch.setattr(recorder, "get_instance", lambda hass: Instance())
    monkeypatch.setattr(statistics, "async_list_statistic_ids", list_statistic_ids)
    hass.config.components.add("recorder")
    return cleared


async def _set_up(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_the_old_sensor_and_its_statistics_are_cleared(
    hass: HomeAssistant, quick_checks, recorder_stand_in
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor", DOMAIN, f"{entry.entry_id}_late_automations_today", config_entry=entry,
        suggested_object_id="latency_sentinel_late_automations_today",
    )
    assert registry.async_get(OLD) is not None
    await _set_up(hass, entry)
    assert registry.async_get(OLD) is None
    assert hass.states.get(OLD) is None
    assert recorder_stand_in == [[OLD]]
    assert hass.states.get("sensor.latency_sentinel_automations_delayed_or_delaying_today") is not None


async def test_statistics_left_after_the_entity_was_deleted_are_cleared(
    hass: HomeAssistant, quick_checks, recorder_stand_in
) -> None:
    """The entity was deleted by hand; its statistics were not."""
    entry = MockConfigEntry(domain=DOMAIN, title=NAME)
    entry.add_to_hass(hass)
    await _set_up(hass, entry)
    assert recorder_stand_in == [[OLD]]


async def test_a_sensor_that_exists_again_under_the_old_name_is_left_alone(
    hass: HomeAssistant, quick_checks, recorder_stand_in
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME)
    entry.add_to_hass(hass)
    hass.states.async_set(OLD, "3")
    await _set_up(hass, entry)
    assert recorder_stand_in == []
    assert hass.states.get(OLD).state == "3"


async def test_without_the_recorder_only_the_entity_is_removed(hass: HomeAssistant, quick_checks) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor", DOMAIN, f"{entry.entry_id}_late_automations_today", config_entry=entry,
        suggested_object_id="latency_sentinel_late_automations_today",
    )
    await _set_up(hass, entry)
    assert registry.async_get(OLD) is None
