# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/dashboard_api.py, Version: 0.0.5 (2026-12-08)

"""The WebSocket commands behind the dashboard, admins only (rule
DASH-01).

`latency_sentinel/status` returns the version and the hash of the page
Home Assistant serves this run, so a tab left open across an update
knows it is out of date (rule DASH-05). `latency_sentinel/subscribe_panel`
sends that hash once, when a tab subscribes: Home Assistant's frontend
subscribes again each time it reconnects, as after the restart that
follows an update, so an open tab hears of the new page without anyone
pressing Refresh. It sends nothing else and holds no listener. `latency_sentinel/period` returns
a period's figures (rule DASH-09). Each view's own command is added with its view.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import probatio as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.loader import async_get_integration

from .const import DATA_PANEL_FILE, DOMAIN
from .figures import PERIODS, async_period

if TYPE_CHECKING:
    from .loop_watch import LoopWatch

_REGISTERED = f"{DOMAIN}_dashboard_api"



@callback
def async_register_dashboard_api(hass: HomeAssistant) -> None:
    """Register the commands once per Home Assistant run."""
    if hass.data.get(_REGISTERED):
        return
    hass.data[_REGISTERED] = True
    websocket_api.async_register_command(hass, ws_status)
    websocket_api.async_register_command(hass, ws_period)
    websocket_api.async_register_command(hass, ws_subscribe_panel)


def _watch(hass: HomeAssistant) -> LoopWatch | None:
    """The running record, or None when Latency Sentinel is not loaded."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            return getattr(entry, "runtime_data", None)
    return None


def _not_loaded(connection: websocket_api.ActiveConnection, msg_id: int) -> None:
    connection.send_error(msg_id, "not_loaded", "Latency Sentinel is not loaded")


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "latency_sentinel/status"})
@websocket_api.async_response
async def ws_status(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The version and the page served this run (rule DASH-05)."""
    watch = _watch(hass)
    if watch is None:
        _not_loaded(connection, msg["id"])
        return
    integration = await async_get_integration(hass, DOMAIN)
    connection.send_result(
        msg["id"],
        {
            "version": str(integration.version),
            "panel": hass.data.get(DATA_PANEL_FILE),
            "monitoring": watch.monitoring,
        },
    )


@websocket_api.require_admin
@websocket_api.websocket_command(
    {"type": "latency_sentinel/period", vol.Optional("period", default="today"): vol.In(PERIODS)}
)
@websocket_api.async_response
async def ws_period(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """A period's figures and its stalls (rules DASH-03, DASH-09)."""
    watch = _watch(hass)
    if watch is None:
        _not_loaded(connection, msg["id"])
        return
    connection.send_result(msg["id"], await async_period(hass, watch, msg["period"]))


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "latency_sentinel/subscribe_panel"})
@callback
def ws_subscribe_panel(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send the page served this run, once, to a tab that subscribes
    (rule DASH-05)."""
    if _watch(hass) is None:
        _not_loaded(connection, msg["id"])
        return
    # Nothing to stop: the subscription only marks the tab as listening.
    connection.subscriptions[msg["id"]] = lambda: None
    connection.send_result(msg["id"])
    connection.send_message(websocket_api.event_message(msg["id"], {"panel": hass.data.get(DATA_PANEL_FILE)}))
