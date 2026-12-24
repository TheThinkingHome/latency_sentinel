# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/diagnostics.py, Version: 0.1.0 (2026-12-24), build 3

"""The diagnostics download: any question about a running Latency
Sentinel. Its own part carries nothing that identifies a household
(rule STOR-02).

Its own times are in UTC. The system details are four fields chosen one
by one from Home Assistant's own system information, never the whole
of it. Building it only copies numbers already held, so it never holds
the event loop.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.system_info import async_get_system_info
from homeassistant.loader import async_get_integration

from . import announcements
from . import LatencySentinelConfigEntry
from .const import CHECK_INTERVAL_SECONDS, DOMAIN, STALL_FLOOR_SECONDS, STALLS_KEPT_PER_DAY

SYSTEM_FIELDS = ("version", "installation_type", "arch", "python_version")


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LatencySentinelConfigEntry
) -> dict[str, Any]:
    """Return the record Latency Sentinel holds."""
    watch = entry.runtime_data
    system = await async_get_system_info(hass)
    integration = await async_get_integration(hass, DOMAIN)
    record = await watch.async_today_record()
    return {
        "latency_sentinel_version": str(integration.version),
        "home_assistant": {field: system.get(field) for field in SYSTEM_FIELDS},
        "monitoring": {
            "on": watch.monitoring,
            "since_utc": watch.monitoring_since.isoformat() if watch.monitoring_since else None,
            "check_interval_seconds": CHECK_INTERVAL_SECONDS,
            "watchdog_look_seconds": watch.watchdog.look,
            "watchdog_running": watch.watchdog.running,
            "stall_floor_seconds": STALL_FLOOR_SECONDS,
        },
        "since_monitoring_started": watch.since_start.as_dict(),
        "today": watch.today.as_dict(),
        "today_stalls": {
            "held": len(watch.today_stalls),
            "listed": min(len(watch.today_stalls), STALLS_KEPT_PER_DAY),
            "kept_at_most": STALLS_KEPT_PER_DAY,
            "stalls": [
                {
                    "ended_utc": stall.ended.isoformat(),
                    "seconds": round(stall.seconds, 4),
                    "during_start_up": stall.during_start_up,
                    "seen_by": stall.seen_by,
                    "look_seconds": stall.look_seconds,
                    "cause": stall.cause.as_dict(),
                    # Python's garbage collection inside it (rule CAUSE-08).
                    **({"garbage_collection_seconds": stall.cleared_seconds} if stall.cleared_seconds else {}),
                    # Pieces of work seen waiting, for a pile-up (rule LOOP-12).
                    **({"waiting_peak": stall.waiting_peak} if stall.waiting_peak else {}),
                    # The timed steps inside it, names only (rule CAUSE-11).
                    **({"outline_mode": stall.outline_mode, "outline": [
                        {"depth": depth, "kind": kind, "name": name, "seconds": seconds}
                        for depth, kind, name, seconds in stall.outline
                    ]} if stall.outline else {}),
                }
                for stall in watch.today_stalls[-STALLS_KEPT_PER_DAY:]
            ],
        },
        # What happened in Home Assistant today (rule EVT-02): kinds,
        # domains and versions only, never an entry's title (rule EVT-06).
        "events_today": [
            {"at_utc": happening.at.isoformat(), "kind": happening.kind, "subject": happening.subject,
             "detail": happening.detail}
            for happening in record.happenings
        ],
        # Each integration's updates today, and whether both places an
        # update runs are timed (rule LOOP-15).
        "updates_today": {
            "timing_fetchers": watch.updates.fetchers,
            "timing_polled_entities": watch.updates.entities,
            "integrations": watch.updates.as_dicts(),
        },
        # Each integration's commands today, those Home Assistant held,
        # and whether commands are timed (rule LOOP-16); every command is
        # kept for the next write (rule LOOP-19).
        # What Device Sentinel says of the devices now, counted only
        # (rule LOOP-20).
        "device_sentinel_states": watch.device_states.as_dict(),
        # The alerts as events: each kind's normals counted, what fired
        # since the start and its cost (rules NOTE-04, NOTE-05).
        "alerts": watch.alerts.as_dict(),
        "commands_today": {
            "timing_commands": watch.commands.installed,
            "commands_waiting_to_be_written": len(watch.commands.unwritten),
            "commands_let_go_unwritten": watch.commands.let_go,
            "integrations": watch.commands.as_dicts(),
        },
        # Device Sentinel's measure of each device's answer, by
        # integration: heard, paired with a command, and told (rule LOOP-17).
        "responses_today": {
            "listening": watch.responses.listening,
            "commands_kept": watch.responses.kept,
            "unpaired": watch.responses.unpaired,
            "unreadable": watch.responses.unreadable,
            "dropped": watch.responses.dropped,
            "answers_waiting_to_be_written": len(watch.responses.unwritten),
            "answers_let_go_unwritten": watch.responses.let_go,
            "integrations": watch.responses.as_dicts(),
        },
        "own_cost": watch.cost(),
        "set_up": watch.set_up,
        # What the user chose to be told, and when (rule NOTE-01).
        "announcements": announcements.settings(dict(entry.options)),
        "budget": watch.budget.as_dict(),
        "automations": watch.automations.summary(),
        "database": await watch.database.async_summary() if watch.database is not None else None,
    }
