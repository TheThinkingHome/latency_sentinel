# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/retired.py, Version: 0.0.3 (2026-12-06)

"""Sensors Latency Sentinel no longer provides, cleared away.

A renamed sensor gets a new entity, and Home Assistant keeps the old
one, unavailable for good, with its long-term statistics. Latency
Sentinel removes both at start-up, so nobody is left with a sensor
that never changes (rule CFG-06).
"""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import CALLBACK_TYPE, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.start import async_at_started

from .const import DOMAIN, LOGGER

# The old keys of sensors that were renamed: "Late automations today"
# became "Automations delayed or delaying today" (rule CFG-06).
RETIRED_SENSOR_KEYS = ("late_automations_today",)


def async_remove_retired(hass: HomeAssistant, entry_id: str) -> CALLBACK_TYPE:
    """Remove the entities of retired sensors now, and their long-term
    statistics once Home Assistant has started (rule CFG-06). Returns
    the means to stop waiting for the start, for an unload before it."""
    registry = er.async_get(hass)
    entity_ids: set[str] = set()
    for key in RETIRED_SENSOR_KEYS:
        entity_id = registry.async_get_entity_id(Platform.SENSOR, DOMAIN, f"{entry_id}_{key}")
        if entity_id is not None:
            registry.async_remove(entity_id)
            entity_ids.add(entity_id)
        # The name Home Assistant gave it, for statistics left behind
        # after the entity itself was deleted.
        entity_ids.add(f"{Platform.SENSOR}.{DOMAIN}_{key}")

    async def _clear_statistics(hass: HomeAssistant) -> None:
        if "recorder" not in hass.config.components:
            return
        # Imported here: the recorder is an optional part of Home Assistant.
        from homeassistant.components.recorder import get_instance  # noqa: PLC0415
        from homeassistant.components.recorder.statistics import async_list_statistic_ids  # noqa: PLC0415

        # Never the statistics of an entity that exists again under the
        # same name.
        gone = {entity_id for entity_id in entity_ids if registry.async_get(entity_id) is None and hass.states.get(entity_id) is None}
        if not gone:
            return
        try:
            kept = [found["statistic_id"] for found in await async_list_statistic_ids(hass, gone)]
            if kept:
                get_instance(hass).async_clear_statistics(kept)
                LOGGER.debug("Cleared the statistics of retired sensors: %s", kept)
        except Exception as err:  # noqa: BLE001 - tidying never stops Latency Sentinel
            LOGGER.debug("Could not clear the statistics of retired sensors: %s", err)

    return async_at_started(hass, _clear_statistics)
