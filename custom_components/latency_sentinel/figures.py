# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/figures.py, Version: 0.0.5 (2026-12-07)

"""The figures the dashboard shows, worked out in one place (rule
DASH-03).

The dashboard's commands only pass these on, and Device Sentinel will
ask for the same answers when it carries a Latency tab, so both always
agree. Anything read from the file is read in a worker thread, never on
the event loop.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.loader import IntegrationNotFound, async_get_integration

from . import events
from .const import AUTOMATIONS_PAUSED
from .database import StoredRunSpan, StoredStall

if TYPE_CHECKING:
    from .loop_watch import LoopWatch

# The newest stalls the page lists; the figures count them all, so a
# house that stalls every few seconds still gets a page that opens
# quickly (rule DASH-03).
LISTED_AT_MOST = 500

# Causes that are not an integration of their own, in the words the
# page shows (rule DASH-04).
NAMES_NOT_INTEGRATIONS = {
    "python": "Python, clearing out memory",
    "homeassistant": "Home Assistant",
    "another_thread": "Code outside the event loop",
    "unknown": "Not known",
}


async def async_names(hass: HomeAssistant, domains: set[str]) -> dict[str, str]:
    """Each cause's name as Home Assistant shows it: an integration's own
    name, or the words above. Names are looked up once and kept by Home
    Assistant, so this reads no file after the first time."""
    names: dict[str, str] = {}
    for domain in domains:
        if domain in NAMES_NOT_INTEGRATIONS:
            names[domain] = NAMES_NOT_INTEGRATIONS[domain]
            continue
        try:
            names[domain] = (await async_get_integration(hass, domain)).name
        except IntegrationNotFound:
            names[domain] = domain
    return names


def stall_kind(integration: str | None) -> str:
    """The kind a stall's cause is, for the dashboard's Kind chip (rule
    DASH-06)."""
    if integration is None or integration == "unknown":
        return "unknown"
    if integration in ("python", "homeassistant", "another_thread"):
        return integration
    return "integration"


def _event_words(kind: str, name: str, detail: str) -> str:
    """What happened, in the words the dashboard shows (rule EVT-02)."""
    if kind == events.STARTED:
        return "Home Assistant started"
    if kind == events.STOPPING:
        return "Home Assistant stopping"
    if kind == events.RESTART_ASKED:
        return "Restart asked for" if detail == "restart" else "Stop asked for"
    if kind == events.SLOW_SET_UP:
        return f"{name} took {detail} s to set up"
    if kind == events.LOADED:
        return f"{name} loaded"
    if kind == events.UNLOADED:
        return f"{name} unloaded"
    if kind == events.FAILED:
        if detail == "setup_retry":
            return f"{name} failed to load, retrying"
        if detail == "failed_unload":
            return f"{name} failed to unload"
        return f"{name} failed to load"
    if kind == events.RELOADED:
        if detail == "reload_core_config":
            return "Core configuration reloaded"
        if detail == "reload_all":
            return "All YAML configuration reloaded"
        if detail == "reload":
            return f"{name} reloaded"
        return f"{name} reloaded ({detail.removeprefix('reload_').replace('_', ' ')})"
    if kind == events.UPDATED:
        return f"{name} updated, {detail}"
    if kind == events.INSTALLED:
        return f"{name} installed, version {detail}" if detail else f"{name} installed"
    if kind == events.REMOVED:
        return f"{name} removed"
    if kind == events.MONITORING_ON:
        return "Monitoring turned on"
    if kind == events.MONITORING_OFF:
        return "Monitoring turned off"
    if kind == events.BACKUP_STARTED:
        return "Backup started"
    if kind == events.BACKUP_FINISHED:
        return "Backup finished"
    return kind


def _runs_during(stall: StoredStall, spans: list[tuple[datetime, datetime, StoredRunSpan]]) -> list[str]:
    """The runs a stall touched: it fell in a run's working stretch, and
    the run recorded its integration (rules AUTO-08, DASH-06)."""
    ended = datetime.fromisoformat(stall.ended_utc)
    began = ended - timedelta(seconds=stall.seconds)
    integration = stall.integration or "unknown"
    names: list[str] = []
    for run_began, run_ended, run in spans:
        if began <= run_ended and ended >= run_began and integration in run.integrations and run.name not in names:
            names.append(run.name)
    return names


async def async_today(hass: HomeAssistant, watch: LoopWatch) -> dict[str, Any]:
    """Today at a glance, every stall today, newest first, and what
    happened in Home Assistant (rules DASH-03, DASH-06). Read from the
    file in a worker thread (rule DASH-02)."""
    record = await watch.async_today_record()
    stalls = record.stalls
    domains = {stall.integration or "unknown" for stall in stalls}
    domains |= {h.subject for h in record.happenings if h.subject and h.subject != "homeassistant"}
    names = await async_names(hass, domains)
    names.setdefault("homeassistant", "Home Assistant")
    running = [stall for stall in stalls if not stall.during_start_up]
    spans = [(datetime.fromisoformat(r.began_utc), datetime.fromisoformat(r.ended_utc), r) for r in record.runs]
    budget = watch.budget
    used = budget.used_percent
    paused = watch.automations.mode == AUTOMATIONS_PAUSED or any(
        step.automations == AUTOMATIONS_PAUSED for step in budget.steps_today
    )
    return {
        "monitoring": watch.monitoring,
        # Stalls while Home Assistant starts are counted apart, as on
        # the sensors (rule LOOP-04); the time held up and the longest
        # count only those after it.
        "stalls": len(running),
        "start_up_stalls": len(stalls) - len(running),
        "held_seconds": round(sum(stall.seconds for stall in running), 3),
        "longest_seconds": round(max((stall.seconds for stall in running), default=0.0), 3),
        "own_seconds_per_hour": (
            round(watch.processor_seconds_per_hour, 2) if watch.processor_seconds_per_hour is not None else None
        ),
        "budget_seconds_per_hour": budget.seconds_per_hour_allowed,
        "budget_used_percent": round(used, 1) if used is not None else None,
        # Runs are kept only while automation timing is on, so a day it
        # was paused undercounts the stalls during an automation.
        "automation_timing_paused_today": paused,
        "listed_at_most": LISTED_AT_MOST,
        "list": [
            {
                "ended": stall.ended_utc,
                "seconds": round(stall.seconds, 3),
                "during_start_up": stall.during_start_up,
                "kind": stall_kind(stall.integration),
                "cause": names[stall.integration or "unknown"],
                "library": stall.library,
                "look_seconds": stall.look_seconds,
                "automations": _runs_during(stall, spans),
            }
            for stall in reversed(stalls[-LISTED_AT_MOST:])
        ],
        "events": [
            {
                "at": happening.at.isoformat(),
                "kind": happening.kind,
                "words": _event_words(happening.kind, names.get(happening.subject, happening.subject),
                                      happening.detail),
            }
            for happening in reversed(record.happenings)
        ],
    }
