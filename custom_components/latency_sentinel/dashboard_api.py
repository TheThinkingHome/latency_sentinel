# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/dashboard_api.py, Version: 0.0.8 (2026-12-18)

"""The WebSocket commands behind the dashboard, admins only (rule
DASH-01).

`latency_sentinel/status` returns the version and the hash of the page
Home Assistant serves this run, so a tab left open across an update
knows it is out of date (rule DASH-05). `latency_sentinel/subscribe_changes`
sends that hash with the change marker, now and whenever the marker
moves: Home Assistant's frontend subscribes again each time it
reconnects, as after the restart that follows an update, so an open tab
hears of the new page, and of new data, without anyone pressing Refresh. `latency_sentinel/period` returns
a period's figures (rule DASH-09). Each view's own command is added with its view.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import probatio as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from . import announcements, settings_page

from .const import DATA_PANEL_FILE, DOMAIN, RELEASE_NOTES_URL
from .figures import PERIODS, DayNotKept, async_automations, async_device_answers, async_devices, async_period, async_stall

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
    websocket_api.async_register_command(hass, ws_automations)
    websocket_api.async_register_command(hass, ws_stall)
    websocket_api.async_register_command(hass, ws_devices)
    websocket_api.async_register_command(hass, ws_device_answers)
    websocket_api.async_register_command(hass, ws_subscribe_changes)
    websocket_api.async_register_command(hass, ws_announcements)
    websocket_api.async_register_command(hass, ws_save_announcements)
    websocket_api.async_register_command(hass, ws_settings)
    websocket_api.async_register_command(hass, ws_save_settings)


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
    version = str(integration.version)
    entry_id = next((e.entry_id for e in hass.config_entries.async_entries(DOMAIN) if e.runtime_data is watch), None)
    switch = er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{entry_id}_monitoring") if entry_id else None
    connection.send_result(
        msg["id"],
        {
            "version": version,
            "panel": hass.data.get(DATA_PANEL_FILE),
            "marker": watch.change_marker,
            "monitoring": watch.monitoring,
            # The Monitoring switch, found by its unique id, so a renamed
            # entity is still the one the page turns on and off (rule DASH-11).
            "monitoring_entity": switch,
            # Full, stalled runs only or paused by the budget (rule BUD-03);
            # off while Monitoring is off.
            "automation_timing": watch.automations.mode if watch.monitoring else "off",
            "release": release(version),
        },
    )


def release(version: str) -> dict[str, str | None]:
    """The release running, and a link to its notes only where the
    version reads as a release tag (rule DASH-12)."""
    tagged = re.fullmatch(r"\d+(?:\.\d+){1,3}", version) is not None
    return {
        "words": f"Latency Sentinel {version}".strip(),
        "url": RELEASE_NOTES_URL.format(version=version) if tagged else None,
    }


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        "type": "latency_sentinel/period",
        vol.Optional("period", default="today"): vol.In(PERIODS),
        vol.Optional("day"): str,
    }
)
@websocket_api.async_response
async def ws_period(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """A period's figures and its stalls (rules DASH-03, DASH-09), or one
    day's, stepped to with Back and Forward (rule DASH-14)."""
    watch = _watch(hass)
    if watch is None:
        _not_loaded(connection, msg["id"])
        return
    try:
        reply = await async_period(hass, watch, msg["period"], msg.get("day"))
    except DayNotKept:
        connection.send_error(msg["id"], "not_kept", "That day is no longer kept.")
        return
    connection.send_result(msg["id"], reply)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        "type": "latency_sentinel/automations",
        vol.Optional("period", default="today"): vol.In(PERIODS),
        vol.Optional("day"): str,
    }
)
@websocket_api.async_response
async def ws_automations(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """A period's automations and their held-up and holding runs (rule
    DASH-17), read when the Automations view asks."""
    watch = _watch(hass)
    if watch is None:
        _not_loaded(connection, msg["id"])
        return
    try:
        reply = await async_automations(hass, watch, msg["period"], msg.get("day"))
    except DayNotKept:
        connection.send_error(msg["id"], "not_kept", "That day is no longer kept.")
        return
    connection.send_result(msg["id"], reply)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        "type": "latency_sentinel/devices",
        vol.Optional("period", default="today"): vol.In(PERIODS),
        vol.Optional("day"): str,
    }
)
@websocket_api.async_response
async def ws_devices(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """A period's answers from Device Sentinel by integration and by
    device (rule DASH-20), read when the Devices view asks."""
    watch = _watch(hass)
    if watch is None:
        _not_loaded(connection, msg["id"])
        return
    try:
        reply = await async_devices(hass, watch, msg["period"], msg.get("day"))
    except DayNotKept:
        connection.send_error(msg["id"], "not_kept", "That day is no longer kept.")
        return
    connection.send_result(msg["id"], reply)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        "type": "latency_sentinel/device_answers",
        vol.Required("device"): str,
        vol.Optional("period", default="today"): vol.In(PERIODS),
        vol.Optional("day"): str,
    }
)
@websocket_api.async_response
async def ws_device_answers(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """One device's answers in a period, newest first (rule DASH-20),
    read when the device is opened."""
    watch = _watch(hass)
    if watch is None:
        _not_loaded(connection, msg["id"])
        return
    try:
        reply = await async_device_answers(hass, watch, msg["device"], msg["period"], msg.get("day"))
    except DayNotKept:
        connection.send_error(msg["id"], "not_kept", "That day is no longer kept.")
        return
    connection.send_result(msg["id"], reply)


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "latency_sentinel/stall", vol.Required("ended"): int})
@websocket_api.async_response
async def ws_stall(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """One stall in full, by when it ended in milliseconds (rule DASH-18)."""
    watch = _watch(hass)
    if watch is None:
        _not_loaded(connection, msg["id"])
        return
    found = await async_stall(hass, watch, msg["ended"])
    if found is None:
        connection.send_error(msg["id"], "not_found", "That stall is no longer kept.")
        return
    connection.send_result(msg["id"], found)


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "latency_sentinel/subscribe_changes"})
@callback
def ws_subscribe_changes(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send the change marker now and whenever it moves, with the page
    served this run (rules DASH-05, DASH-10). Home Assistant's frontend
    subscribes again when it reconnects after a restart, so the first
    marker after an update reaches an open tab without anyone pressing
    Refresh."""
    watch = _watch(hass)
    if watch is None:
        _not_loaded(connection, msg["id"])
        return

    @callback
    def _forward(marker: int) -> None:
        connection.send_message(
            websocket_api.event_message(msg["id"], {"marker": marker, "panel": hass.data.get(DATA_PANEL_FILE)})
        )

    connection.subscriptions[msg["id"]] = watch.async_subscribe_changes(_forward)
    connection.send_result(msg["id"])
    _forward(watch.change_marker)


def _entry_of(hass: HomeAssistant, watch: LoopWatch) -> Any:
    return next((e for e in hass.config_entries.async_entries(DOMAIN) if getattr(e, "runtime_data", None) is watch), None)


async def _announcements_reply(hass: HomeAssistant, watch: LoopWatch, chosen: dict[str, Any]) -> dict[str, Any]:
    """The settings, what each would have fired yesterday, and the voice
    assistants there are to speak on (rules NOTE-01, NOTE-03)."""
    yesterday = dt_util.now().date() - timedelta(days=1)
    counts: dict[str, Any] = {}
    if watch.database is not None and watch.database.is_open:
        counts = await watch.database.async_announcement_counts(yesterday, chosen)
    voice_assistants = sorted(
        ({"entity_id": state.entity_id, "name": state.name}
         for domain in ("assist_satellite", "media_player") for state in hass.states.async_all(domain)),
        key=lambda one: one["name"].casefold(),
    )
    return {
        "settings": chosen,
        "kinds": [kind.key for kind in announcements.KINDS],
        "counted_day": yesterday.isoformat(),
        "counts": counts,
        "voice_assistants": voice_assistants,
    }


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "latency_sentinel/announcements"})
@websocket_api.async_response
async def ws_announcements(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The Alerts view (rule NOTE-01)."""
    watch = _watch(hass)
    entry = _entry_of(hass, watch) if watch is not None else None
    if watch is None or entry is None:
        _not_loaded(connection, msg["id"])
        return
    reply = await _announcements_reply(hass, watch, announcements.settings(dict(entry.options)))
    connection.send_result(msg["id"], reply)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "latency_sentinel/announcements/save", vol.Required("settings"): dict}
)
@websocket_api.async_response
async def ws_save_announcements(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Keep the settings and answer with the counts at them. Latency
    Sentinel is not set up again for this change alone (rule NOTE-01)."""
    watch = _watch(hass)
    entry = _entry_of(hass, watch) if watch is not None else None
    if watch is None or entry is None:
        _not_loaded(connection, msg["id"])
        return
    try:
        chosen = announcements.checked(msg["settings"])
    except vol.Invalid as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, announcements.CONF_ANNOUNCEMENTS: chosen}
    )
    connection.send_result(msg["id"], await _announcements_reply(hass, watch, chosen))


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "latency_sentinel/settings", vol.Optional("language"): str})
@websocket_api.async_response
async def ws_settings(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The Settings page, in the person's language (rule DASH-22)."""
    watch = _watch(hass)
    entry = _entry_of(hass, watch) if watch is not None else None
    if watch is None or entry is None:
        _not_loaded(connection, msg["id"])
        return
    language = msg.get("language") or hass.config.language
    connection.send_result(msg["id"], await settings_page.async_page(hass, entry, language))


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "latency_sentinel/settings/save", vol.Required("changes"): dict,
     vol.Optional("language"): str}
)
@websocket_api.async_response
async def ws_save_settings(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Save the page's changes through the settings screen (rule DASH-22)."""
    watch = _watch(hass)
    entry = _entry_of(hass, watch) if watch is not None else None
    if watch is None or entry is None:
        _not_loaded(connection, msg["id"])
        return
    language = msg.get("language") or hass.config.language
    connection.send_result(msg["id"], await settings_page.async_save(hass, entry, msg["changes"], language))
