# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_alerts.py, Version: 0.0.8 (2026-12-19)

"""Each one's own alert floor, and the events (rules NOTE-04, NOTE-05)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from homeassistant.core import CoreState, HomeAssistant, callback

from custom_components.latency_sentinel import announcements, normals
from custom_components.latency_sentinel.alerts import Alerts, event_type
from custom_components.latency_sentinel.cause import Cause
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics

# A light's answers over a day, in seconds, with two odd ones, as on a
# tester's master bath sink light.
LIGHT = [0.18, 0.19, 0.2, 0.21, 0.22, 0.19, 0.2, 0.21, 0.185, 0.205, 0.195, 0.215, 3.85, 9.43]
# A blind, steady at about 2.2 seconds, nothing odd.
BLIND = [2.1, 2.2, 2.3, 2.15, 2.25, 2.2, 2.18, 2.22, 2.16, 2.24]


def test_the_odd_times_are_set_aside_and_the_floor_falls_between() -> None:
    light = normals.fit(LIGHT)
    assert light is not None
    assert light.set_aside == 2 and light.times == len(LIGHT)
    assert (light.low, light.high) == (0.18, 0.22)
    # Above every time kept, below every time set aside above.
    assert 0.22 <= light.floor < 3.85
    blind = normals.fit(BLIND)
    assert blind is not None and blind.set_aside == 0
    # Nothing odd: the spread gives the floor its room above the longest.
    assert blind.floor > blind.high == 2.3


def test_the_percentage_moves_the_floor_and_never_below_the_floors() -> None:
    normal = normals.Normal(typical=0.2, floor=0.55, low=0.09, high=0.54, times=100, set_aside=2)
    assert normal.alert_floor(0) == pytest.approx(0.55)
    assert normal.alert_floor(10) == pytest.approx(0.605)
    assert normal.alert_floor(-10) == pytest.approx(0.495)
    # Never below 0.2 s for anything.
    assert normal.alert_floor(-90) == normals.GLOBAL_FLOOR
    # Never below the shortest time kept.
    slow = normals.Normal(typical=2.2, floor=3.1, low=1.59, high=2.3, times=18, set_aside=0)
    assert slow.alert_floor(-90) == 1.59


def test_too_few_times_take_the_week_or_wait() -> None:
    assert normals.fit(LIGHT[:9]) is None
    found = normals.fit_all({"light.a": LIGHT[:3], "light.b": LIGHT}, {"light.a": LIGHT * 2, "light.c": LIGHT[:5]})
    assert set(found) == {"light.a", "light.b"}
    assert found["light.a"].times == len(LIGHT) * 2


def _alerts(hass: HomeAssistant, **kinds: dict) -> Alerts:
    alerts = Alerts(hass)
    chosen = announcements.defaults()
    chosen["on"] = True
    for key, change in kinds.items():
        chosen["kinds"][key].update(change)
    alerts.settings = chosen
    alerts.normals = {
        "device_latency": {"light.sink": normals.fit(LIGHT)},
        "combined_latency": {"light.sink": normals.fit(LIGHT)},
        "automations_delayed": {"automation.hall": normals.fit(LIGHT)},
    }
    return alerts


def _heard(hass: HomeAssistant, kind: str) -> list[dict]:
    heard: list[dict] = []
    hass.bus.async_listen(event_type(kind), callback(lambda event: heard.append(dict(event.data))))
    return heard


def _answer(device_ms: int, home_ms: int = 10, entity_id: str = "light.sink") -> SimpleNamespace:
    return SimpleNamespace(entity_id=entity_id, device_ms=device_ms, home_ms=home_ms, who="automation.hall")


async def test_a_device_over_its_own_floor_fires_its_event(hass: HomeAssistant) -> None:
    hass.states.async_set("light.sink", "on", {"friendly_name": "Sink light"})
    alerts = _alerts(hass, device_latency={"event": True}, combined_latency={"event": True})
    device = _heard(hass, "device_latency")
    combined = _heard(hass, "combined_latency")
    for ms in (200, 3850):
        alerts.answer(_answer(ms))
    # One with no normal yet is never told.
    alerts.answer(_answer(9000, entity_id="light.new"))
    await hass.async_block_till_done()
    assert [e["seconds"] for e in device] == [3.85]
    assert device[0]["name"] == "Sink light" and device[0]["sent_by"] == "automation.hall"
    assert device[0]["alert_floor_seconds"] < 3.85 and device[0]["typical_seconds"] < 0.25
    assert [e["seconds"] for e in combined] == [3.86]
    assert alerts.fired == {"device_latency": 1, "combined_latency": 1}


async def test_the_percentage_chosen_moves_when_it_fires(hass: HomeAssistant) -> None:
    alerts = _alerts(hass, device_latency={"event": True, "event_percent": 2000})
    heard = _heard(hass, "device_latency")
    alerts.answer(_answer(3850))
    await hass.async_block_till_done()
    assert heard == []


@pytest.mark.parametrize("change", [{"on": False}, {"box": False}])
async def test_nothing_fires_until_chosen(hass: HomeAssistant, change: dict) -> None:
    alerts = _alerts(hass, device_latency={"event": change.get("box", True)})
    alerts.settings["on"] = change.get("on", True)
    heard = _heard(hass, "device_latency")
    alerts.answer(_answer(9430))
    await hass.async_block_till_done()
    assert heard == []


@pytest.mark.parametrize("suppress", [True, False])
async def test_restarts_and_backups_are_suppressed_when_ticked(hass: HomeAssistant, suppress: bool) -> None:
    alerts = _alerts(hass, device_latency={"event": True})
    alerts.settings["suppress_restarts"] = alerts.settings["suppress_backups"] = suppress
    heard = _heard(hass, "device_latency")
    alerts.backing_up = True
    alerts.answer(_answer(9430))
    alerts.backing_up = False
    hass.set_state(CoreState.starting)
    alerts.answer(_answer(9430))
    hass.set_state(CoreState.running)
    await hass.async_block_till_done()
    assert len(heard) == (0 if suppress else 2)


async def test_command_and_home_assistant_latency_go_by_seconds(hass: HomeAssistant) -> None:
    alerts = _alerts(hass, command_latency={"event": True}, home_assistant_latency={"event": True})
    commands = _heard(hass, "command_latency")
    stalls = _heard(hass, "home_assistant_latency")
    for held in (500, 1500):
        alerts.command(SimpleNamespace(entity_id="cover.gate", held_ms=held, held_by="python", who="person"))
    cause = Cause("hue", None, (), 1)
    alerts.stall(SimpleNamespace(seconds=1.2, seen_by="watchdog", cause=cause))
    alerts.stall(SimpleNamespace(seconds=0.6, seen_by="watchdog", cause=cause))
    # A wait for the workers is not a freeze.
    alerts.stall(SimpleNamespace(seconds=9.0, seen_by="workers", cause=cause))
    await hass.async_block_till_done()
    assert [(e["seconds"], e["held_by"]) for e in commands] == [(1.5, "python")]
    assert stalls == [{"seconds": 1.2, "caused_by": "hue"}]


async def test_runs_delayed_and_delaying(hass: HomeAssistant) -> None:
    alerts = _alerts(hass, automations_delayed={"event": True}, automations_delaying={"event": True})
    delayed = _heard(hass, "automations_delayed")
    delaying = _heard(hass, "automations_delaying")

    def run(own: float, held: list[dict], caused: list[str]) -> SimpleNamespace:
        return SimpleNamespace(entity_id="automation.hall", name="Hall", own_seconds=own, delayed_by=["hue"],
                               delaying=caused, held=held)

    alerts.run(run(0.2, [], []))
    alerts.run(run(4.0, [{"seconds": 1.4, "caused": True}, {"seconds": 3.0, "caused": False}], ["python"]))
    await hass.async_block_till_done()
    assert [(e["seconds"], e["held_by"]) for e in delayed] == [(4.0, ["hue"])]
    assert delaying == [{"entity_id": "automation.hall", "name": "Hall", "seconds": 1.4, "caused_by": ["python"]}]


async def test_slow_updates_fire_as_they_turn_slow_and_back(hass: HomeAssistant) -> None:
    alerts = _alerts(hass, slow_updates={"event": True})
    heard = _heard(hass, "slow_updates")
    alerts.update(True, "met", "Weather", 42.0, 3.0)
    alerts.update(False, "met", "Weather", 42.0, None)
    await hass.async_block_till_done()
    assert [(e["state"], e["seconds"], e["usual_seconds"]) for e in heard] == [("slow", 42.0, 3.0), ("usual", 42.0, None)]


async def test_the_watch_tells_the_alerts_and_counts_their_cost(hass: HomeAssistant, loaded_entry) -> None:
    """Each thing measured reaches the alerts, whose time is Latency
    Sentinel's own, and the diagnostics say what they hold."""
    watch = loaded_entry.runtime_data
    assert watch.responses.on_alert == watch.alerts.answer
    assert watch.commands.on_alert == watch.alerts.command
    assert watch.automations.on_alert == watch.alerts.run
    before = watch.own_processor_seconds()
    watch.alerts.processor_seconds += 1.0
    assert watch.own_processor_seconds() == pytest.approx(before + 1.0)
    chosen = announcements.defaults()
    chosen["on"] = True
    chosen["kinds"]["home_assistant_latency"]["event"] = True
    watch.alerts.settings = chosen
    heard = _heard(hass, "home_assistant_latency")
    watch.record_stall(1.5, Cause("hue", None, (), 1))
    await hass.async_block_till_done()
    assert [e["seconds"] for e in heard] == [1.5]
    diagnostics = await async_get_config_entry_diagnostics(hass, loaded_entry)
    assert diagnostics["alerts"]["fired_since_start"] == {"home_assistant_latency": 1}
