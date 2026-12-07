# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/sensor.py, Version: 0.0.4 (2026-12-07)

"""The two sensors that show today's stalls (rule CFG-03).

They update only when a stall is recorded, at midnight, and when
monitoring starts or stops, so a quiet day adds nothing to Home
Assistant's history. Start-up stalls are left out of both.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from . import LatencySentinelConfigEntry
from .const import DOMAIN, SIGNAL_AUTOMATION_STALLED, SIGNAL_UPDATED
from .entity import LatencySentinelEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LatencySentinelConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    version = str((await async_get_integration(hass, DOMAIN)).version)
    watch = entry.runtime_data
    async_add_entities(
        [
            WorstStallTodaySensor(watch, entry.entry_id, "worst_stall_today", version),
            LastStallSensor(watch, entry.entry_id, "last_stall", version),
            OwnProcessorTimeSensor(watch, entry.entry_id, "own_processor_time", version),
            StalledAutomationsTodaySensor(watch, entry.entry_id, "automations_delayed_or_delaying_today", version),
        ]
    )


class StallSensor(LatencySentinelEntity, SensorEntity):
    """A sensor that redraws when the watch says something changed."""

    async def async_added_to_hass(self) -> None:
        """Listen for the watch's updates."""
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_UPDATED, self._updated)
        )

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Unavailable while monitoring is off: nothing is measured."""
        return self.watch.monitoring


class WorstStallTodaySensor(StallSensor):
    """The longest stall today, in seconds; 0 before the first."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2

    @property
    def native_value(self) -> float:
        """Today's worst stall, start-up stalls left out."""
        return round(self.watch.today.worst_seconds, 3)


class LastStallSensor(StallSensor):
    """When the last stall today ended; no value before the first. Its
    cause attribute names the integration that was running."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        """The end of today's last stall, start-up stalls left out."""
        return self.watch.last_stall.ended if self.watch.last_stall else None

    @property
    def extra_state_attributes(self) -> dict[str, str] | None:
        """The integration that was running, or unknown (rule CFG-03)."""
        stall = self.watch.last_stall
        if stall is None:
            return None
        return {"cause": stall.cause.integration or "unknown"}


class OwnProcessorTimeSensor(StallSensor):
    """Latency Sentinel's own processor time over the last 15 minutes, in
    seconds per hour, the figure the budget decides on, updated on the
    quarter hour (rules CFG-04, LOOP-08). Beside it, the budget, the time
    actually used in the last clock hour, and the delay each check adds
    to the event loop. Home Assistant's statistics keep each hour's mean.
    No value until the first quarter hour."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> float | None:
        """Processor seconds per hour, over the last 15 minutes."""
        per_hour = self.watch.processor_seconds_per_hour
        return round(per_hour, 3) if per_hour is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, float | str | None]:
        """The budget and how much of it is used, the look and the
        automation timing it leaves (rule BUD-08), the last clock hour,
        then the per-minute figure and the check's delay to the loop."""
        budget = self.watch.budget
        used = budget.used_percent
        attributes: dict[str, float | str | None] = {
            "budget_seconds_per_hour": budget.seconds_per_hour_allowed,
            "budget_used_percent": round(used, 1) if used is not None else None,
            "look_seconds": self.watch.watchdog.look,
            "automation_timing": budget.automations,
        }
        last_hour = self.watch.last_hour
        if last_hour is not None:
            seconds, began, ended = last_hour
            attributes |= {
                "last_hour_seconds": round(seconds, 3),
                "last_hour_from": dt_util.as_local(began).isoformat(timespec="minutes"),
                "last_hour_to": dt_util.as_local(ended).isoformat(timespec="minutes"),
            }
        per_hour = self.watch.processor_seconds_per_hour
        if per_hour is not None:
            mean, longest = self.watch.check_delay_microseconds()
            attributes |= {
                "seconds_per_minute": round(per_hour / 60, 4),
                "delay_per_check_microseconds": mean,
                "longest_delay_microseconds": longest,
            }
        return attributes


class StalledAutomationsTodaySensor(StallSensor):
    """How many automation runs today a stall delayed, or that caused one,
    with the last one's details beside it (rule AUTO-07)."""

    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    async def async_added_to_hass(self) -> None:
        """Also redraw when such a run is found."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_AUTOMATION_STALLED, self._updated)
        )

    @property
    def native_value(self) -> int:
        """Such runs today; 0 at midnight."""
        return self.watch.automations.stalled_today

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """The last such run: which automation, when, its own time, its
        normal, its slowest step, and the stalls that delayed it or that
        it caused."""
        run = self.watch.automations.last_stalled
        if run is None:
            return None
        return {
            "automation": run.entity_id,
            "started": run.started.isoformat(),
            "own_seconds": round(run.own_seconds, 3),
            "normal_seconds": None if run.normal_seconds is None else round(run.normal_seconds, 3),
            "slowest_step": None if run.slowest is None else run.slowest.kind,
            "delayed_by": ", ".join(run.delayed_by) or None,
            "delaying": ", ".join(run.delaying) or None,
        }

