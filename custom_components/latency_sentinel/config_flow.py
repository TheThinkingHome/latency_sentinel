# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/config_flow.py, Version: 0.0.2 (2026-12-03)

"""The setup screen, one entry for the whole house, and the settings
screen, which holds the Storage Write Interval (rule CFG-05).

Home Assistant refuses a second entry on its own, because the manifest
declares a single config entry.
"""

from __future__ import annotations

from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_STORAGE_WRITE_MINUTES,
    DEFAULT_STORAGE_WRITE_MINUTES,
    DOMAIN,
    NAME,
    STORAGE_WRITE_MINUTES_RANGE,
)


class LatencySentinelConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add Latency Sentinel with one confirmation."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask once, then create the entry."""
        if user_input is not None:
            return self.async_create_entry(title=NAME, data={})
        return self.async_show_form(step_id="user")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """The settings screen."""
        return LatencySentinelOptionsFlow()


class LatencySentinelOptionsFlow(OptionsFlow):
    """One screen: the Storage Write Interval, Device Sentinel's name,
    key and range (rule CFG-05)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the setting, or save it."""
        if user_input is not None:
            return self.async_create_entry(
                data={CONF_STORAGE_WRITE_MINUTES: int(user_input[CONF_STORAGE_WRITE_MINUTES])}
            )
        low, high = STORAGE_WRITE_MINUTES_RANGE
        current = self.config_entry.options.get(CONF_STORAGE_WRITE_MINUTES, DEFAULT_STORAGE_WRITE_MINUTES)
        schema = vol.Schema(
            {
                vol.Required(CONF_STORAGE_WRITE_MINUTES, default=current): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=low, max=high, step=1,
                        unit_of_measurement="min", mode=selector.NumberSelectorMode.SLIDER,
                    )
                )
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)

