# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/config_flow.py, Version: 0.0.9 (2026-12-22)

"""The setup screen, one entry for the whole house, and the settings
screen, which holds the Storage Write Interval (rule CFG-05) and the
budget (rules BUD-01, BUD-03).

Home Assistant refuses a second entry on its own, because the manifest
declares a single config entry.
"""

from __future__ import annotations

from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .announcements import CONF_ANNOUNCEMENTS
from .const import (
    BUDGET_SECONDS_RANGE,
    CONF_BUDGET_SECONDS,
    CONF_FULL_DETAIL,
    CONF_STALL_OUTLINE,
    CONF_STORAGE_WRITE_MINUTES,
    DELTAS,
    DEFAULT_BUDGET_SECONDS,
    DEFAULT_FULL_DETAIL,
    DEFAULT_STALL_OUTLINE,
    DEFAULT_STORAGE_WRITE_MINUTES,
    DETECTION_KINDS,
    DETECTION_KINDS_SHOWN,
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
    key and range (rule CFG-05), then the budget and what is kept at full
    detail (rules BUD-01, BUD-03), then whether each stall's outline is
    kept (rule CFG-07), and the alert floors' deltas (rule CFG-08)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the setting, or save it."""
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_STORAGE_WRITE_MINUTES: int(user_input[CONF_STORAGE_WRITE_MINUTES]),
                    CONF_BUDGET_SECONDS: int(user_input[CONF_BUDGET_SECONDS]),
                    CONF_FULL_DETAIL: [
                        kind for kind in DETECTION_KINDS if kind in user_input.get(CONF_FULL_DETAIL, [])
                    ],
                    CONF_STALL_OUTLINE: bool(user_input.get(CONF_STALL_OUTLINE, DEFAULT_STALL_OUTLINE)),
                    # The alert floors' deltas (rule CFG-08).
                    **{key: float(user_input.get(key, DELTAS[key][0])) for key in DELTAS},
                    # Set on the dashboard, kept as they are (rule NOTE-01).
                    **{key: value for key, value in self.config_entry.options.items() if key == CONF_ANNOUNCEMENTS},
                }
            )
        options = self.config_entry.options
        low, high = STORAGE_WRITE_MINUTES_RANGE
        budget_low, budget_high = BUDGET_SECONDS_RANGE
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_STORAGE_WRITE_MINUTES,
                    default=options.get(CONF_STORAGE_WRITE_MINUTES, DEFAULT_STORAGE_WRITE_MINUTES),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=low, max=high, step=1,
                        unit_of_measurement="min", mode=selector.NumberSelectorMode.SLIDER,
                    )
                ),
                vol.Required(
                    CONF_BUDGET_SECONDS, default=options.get(CONF_BUDGET_SECONDS, DEFAULT_BUDGET_SECONDS)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=budget_low, max=budget_high, step=1,
                        unit_of_measurement="s/h", mode=selector.NumberSelectorMode.SLIDER,
                    )
                ),
                vol.Optional(
                    CONF_FULL_DETAIL, default=options.get(CONF_FULL_DETAIL, DEFAULT_FULL_DETAIL)
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=list(DETECTION_KINDS_SHOWN), multiple=True,
                        mode=selector.SelectSelectorMode.LIST, translation_key=CONF_FULL_DETAIL,
                    )
                ),
                vol.Optional(
                    CONF_STALL_OUTLINE, default=options.get(CONF_STALL_OUTLINE, DEFAULT_STALL_OUTLINE)
                ): selector.BooleanSelector(),
                # The alert floors' deltas, as sliders, as Device
                # Sentinel's freeze deltas are (rule CFG-08).
                **{
                    vol.Required(key, default=options.get(key, default)): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=low, max=high, step=step,
                            unit_of_measurement="s", mode=selector.NumberSelectorMode.SLIDER,
                        )
                    )
                    for key, (default, (low, high), step) in DELTAS.items()
                },
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)

