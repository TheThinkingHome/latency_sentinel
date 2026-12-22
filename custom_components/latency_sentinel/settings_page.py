# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/settings_page.py, Version: 0.0.9 (2026-12-22)

"""The dashboard's Settings page (rule DASH-22).

The page shows the settings screen's own settings under headings, each
with the name, help and choices Configure gives it, in the person's
language, and the value Configure would show. Saving goes through the
settings screen itself, so its checks apply, and the running watch
takes the change as it takes any change there (rule CFG-05).
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers.translation import async_get_translations

from .const import (
    BUDGET_SECONDS_RANGE,
    CONF_BUDGET_SECONDS,
    CONF_FULL_DETAIL,
    CONF_STALL_OUTLINE,
    CONF_STORAGE_WRITE_MINUTES,
    DEFAULT_BUDGET_SECONDS,
    DEFAULT_FULL_DETAIL,
    DEFAULT_STALL_OUTLINE,
    DEFAULT_STORAGE_WRITE_MINUTES,
    DELTAS,
    DETECTION_KINDS_SHOWN,
    DOMAIN,
    STORAGE_WRITE_MINUTES_RANGE,
)

# Said when the settings screen refuses a value, never a code.
REFUSED = "A setting has a value that is not allowed, so nothing was saved."
# The headings, in order, and the settings under each.
HEADINGS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("storage", "Storage", (CONF_STORAGE_WRITE_MINUTES,)),
    ("budget", "Processor Budget", (CONF_BUDGET_SECONDS, CONF_FULL_DETAIL, CONF_STALL_OUTLINE)),
    ("floors", "Alert Floors", tuple(DELTAS)),
)


def _values(entry: ConfigEntry) -> dict[str, Any]:
    """Each setting's value as the settings screen would show it."""
    options = entry.options
    return {
        CONF_STORAGE_WRITE_MINUTES: options.get(CONF_STORAGE_WRITE_MINUTES, DEFAULT_STORAGE_WRITE_MINUTES),
        CONF_BUDGET_SECONDS: options.get(CONF_BUDGET_SECONDS, DEFAULT_BUDGET_SECONDS),
        CONF_FULL_DETAIL: list(options.get(CONF_FULL_DETAIL, DEFAULT_FULL_DETAIL)),
        CONF_STALL_OUTLINE: bool(options.get(CONF_STALL_OUTLINE, DEFAULT_STALL_OUTLINE)),
        **{key: float(options.get(key, default)) for key, (default, _range, _step) in DELTAS.items()},
    }


async def async_page(hass: HomeAssistant, entry: ConfigEntry, language: str) -> dict[str, Any]:
    """The page: each heading and its settings, with Configure's words."""
    prefix = f"component.{DOMAIN}.options.step.init"
    words = await async_get_translations(hass, language, "options", [DOMAIN])
    choices = await async_get_translations(hass, language, "selector", [DOMAIN])
    values = _values(entry)

    def field(key: str) -> dict[str, Any]:
        found: dict[str, Any] = {
            "id": key,
            "name": words.get(f"{prefix}.data.{key}", key),
            "help": words.get(f"{prefix}.data_description.{key}", ""),
            "value": values[key],
        }
        if key == CONF_STORAGE_WRITE_MINUTES:
            found |= {"kind": "number", "min": STORAGE_WRITE_MINUTES_RANGE[0], "max": STORAGE_WRITE_MINUTES_RANGE[1],
                      "unit": "min"}
        elif key == CONF_BUDGET_SECONDS:
            found |= {"kind": "number", "min": BUDGET_SECONDS_RANGE[0], "max": BUDGET_SECONDS_RANGE[1], "unit": "s/h"}
        elif key == CONF_STALL_OUTLINE:
            found |= {"kind": "switch"}
        elif key in DELTAS:
            _default, (low, high), step = DELTAS[key]
            found |= {"kind": "number", "min": low, "max": high, "step": step, "unit": "s"}
        else:
            found |= {"kind": "choices", "choices": [
                {"value": kind, "name": choices.get(f"component.{DOMAIN}.selector.{key}.options.{kind}", kind)}
                for kind in DETECTION_KINDS_SHOWN
            ]}
        return found

    return {"headings": [
        {"id": heading, "title": title, "fields": [field(key) for key in keys]}
        for heading, title, keys in HEADINGS
    ]}


async def async_save(
    hass: HomeAssistant, entry: ConfigEntry, changes: dict[str, Any], language: str
) -> dict[str, Any]:
    """Save the changes through the settings screen, with every setting
    not changed kept as it is. Returns the page as saved, or the
    screen's refusal."""
    known = {key for _, _, keys in HEADINGS for key in keys}
    asked = {**_values(entry), **{key: value for key, value in changes.items() if key in known}}
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    try:
        result = await hass.config_entries.options.async_configure(flow["flow_id"], asked)
    except InvalidData:
        # The screen's own checks refused a value; nothing is saved.
        hass.config_entries.options.async_abort(flow["flow_id"])
        return {"saved": False, "error": REFUSED}
    if result["type"] is not FlowResultType.CREATE_ENTRY:
        hass.config_entries.options.async_abort(flow["flow_id"])
        return {"saved": False, "error": REFUSED}
    # The settings screen has kept the options by now, so the page is
    # read again here, as saved.
    return {"saved": True, "page": await async_page(hass, entry, language)}
