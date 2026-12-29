# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_alerts.py, Version: 1.5.1 (2026-12-29)

"""Each one's own alert floor, the events, speaking them and the test
alert (rules NOTE-04 to NOTE-07)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.util import dt as dt_util

from custom_components.latency_sentinel import announcements, normals
from custom_components.latency_sentinel.alerts import Alerts, event_type, quiet
from custom_components.latency_sentinel.cause import Cause
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics

# These tests say which stalls there were; the machine adds none of its own.
pytestmark = pytest.mark.usefixtures("only_told_stalls")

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
    # The longest time kept and a grace: below every time set aside above.
    assert 0.22 < light.floor < 3.85
    blind = normals.fit(BLIND)
    assert blind is not None and blind.set_aside == 0
    # Nothing odd: the grace gives the floor its room above the longest.
    assert blind.floor > blind.high == 2.3


# Automations' deltas and reference times, as set by default.
AUTOMATION_CURVE = ((0.5, 30.0), (0.1, 60.0))


def test_the_grace_follows_a_curve_through_the_two_deltas() -> None:
    """The grace is delta-low at the fast reference and delta-high at the
    slow one, between them on the curve, and never outside the two, as
    Device Sentinel's freeze grace (rules NOTE-04, CFG-08)."""
    deltas, references = AUTOMATION_CURVE
    assert normals.grace(0.1, deltas, references) == pytest.approx(0.5)
    assert normals.grace(60.0, deltas, references) == pytest.approx(30.0)
    assert normals.grace(0.001, deltas, references) == 0.5
    assert normals.grace(600.0, deltas, references) == 30.0
    middle = normals.grace(2.0, deltas, references)
    assert 0.5 < middle < 30.0 and middle > normals.grace(1.0, deltas, references)


def test_a_fast_and_a_two_speed_automation_each_get_a_fair_floor() -> None:
    """A run of a hundredth of a second alerts only past about half a
    second; one that takes 0.003 s or 14 s, by what it has to do, past
    its 14 s and a grace, not past forty minutes (rule NOTE-04)."""
    deltas, references = AUTOMATION_CURVE
    fast = normals.fit([0.01, 0.012, 0.011, 0.009, 0.01, 0.013, 0.01, 0.011, 0.012, 0.01], deltas, references)
    assert fast is not None and 0.5 < fast.alert_floor(0) < 0.53
    two_speed = normals.fit([0.003] * 8 + [14.0] * 4, deltas, references)
    assert two_speed is not None and two_speed.high == 14.0
    assert 14.0 + 0.5 < two_speed.alert_floor(0) < 14.0 + 30.0
    # The default curve, a device's, gives a fast device its own margin.
    device = normals.fit([0.2] * 10)
    assert device is not None and 0.2 + 0.3 < device.alert_floor(0) < 0.2 + 5.0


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
    # Yesterday's range is yesterday's, whatever the week held.
    assert found["light.a"].yesterday == (min(LIGHT[:3]), max(LIGHT[:3]))
    assert set(found) == {"light.a", "light.b"}
    assert found["light.a"].times == len(LIGHT) * 2



def test_a_press_at_the_switch_is_not_a_devices_normal() -> None:
    """An answer late enough to be someone at the switch is left out of
    what is normal: two presses would teach that a fan may take 41
    seconds. A device that is late half the time is a slow one and keeps
    them (rules NOTE-04, LOOP-17)."""
    fan = [(0.2, False)] * 8 + [(10.19, True), (41.122, True)]
    assert normals.without_presses(fan) == [0.2] * 8
    gate = [(15.0, True)] * 6 + [(4.0, False)] * 4
    assert normals.without_presses(gate) == [15.0] * 6 + [4.0] * 4
    assert normals.without_presses([]) == []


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
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [e["seconds"] for e in device] == [3.85]
    assert device[0]["name"] == "Sink light" and device[0]["sent_by"] == "automation.hall"
    assert device[0]["alert_floor_seconds"] < 3.85 and device[0]["typical_seconds"] < 0.25
    assert [e["seconds"] for e in combined] == [3.86]
    assert alerts.fired == {"device_latency": 1, "combined_latency": 1}


async def test_the_percentage_chosen_moves_when_it_fires(hass: HomeAssistant) -> None:
    alerts = _alerts(hass, device_latency={"event": True, "event_percent": 2000})
    heard = _heard(hass, "device_latency")
    alerts.answer(_answer(3850))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert heard == []


@pytest.mark.parametrize("change", [{"on": False}, {"box": False}])
async def test_nothing_fires_until_chosen(hass: HomeAssistant, change: dict) -> None:
    alerts = _alerts(hass, device_latency={"event": change.get("box", True)})
    alerts.settings["on"] = change.get("on", True)
    heard = _heard(hass, "device_latency")
    alerts.answer(_answer(9430))
    await hass.async_block_till_done(wait_background_tasks=True)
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
    await hass.async_block_till_done(wait_background_tasks=True)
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
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [(e["seconds"], e["held_by"]) for e in commands] == [(1.5, "python")]
    assert stalls == [{"seconds": 1.2, "caused_by": "hue"}]


async def test_runs_delayed_and_delaying(hass: HomeAssistant) -> None:
    alerts = _alerts(hass, automations_delayed={"event": True}, automations_delaying={"event": True})
    delayed = _heard(hass, "automations_delayed")
    delaying = _heard(hass, "automations_delaying")

    def run(own: float, held: list[dict], caused: list[str]) -> SimpleNamespace:
        return SimpleNamespace(entity_id="automation.hall", name="Hall", own_seconds=own, delayed_by=["hue"],
                               delaying=caused, held=held, called_by=None)

    alerts.run(run(0.2, [], []))
    alerts.run(run(4.0, [{"seconds": 1.4, "caused": True}, {"seconds": 3.0, "caused": False}], ["python"]))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [(e["seconds"], e["held_by"]) for e in delayed] == [(4.0, ["hue"])]
    assert delaying == [{"entity_id": "automation.hall", "name": "Hall", "seconds": 1.4, "caused_by": ["python"]}]


async def test_slow_updates_fire_as_they_turn_slow_and_back(hass: HomeAssistant) -> None:
    """Both changes are events, with how slow; back to the usual pace says
    how many slow updates there were (rule NOTE-08)."""
    alerts = _alerts(hass, slow_updates={"event": True})
    heard = _heard(hass, "slow_updates")
    alerts.update(True, "met", "Weather", 42.0, 3.0, 30.0)
    alerts.update(False, "met", "Weather", 42.0, None, slow_updates=2)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [(e["state"], e["seconds"], e["usual_seconds"], e["interval_seconds"]) for e in heard] == [
        ("slow", 42.0, 3.0, 30.0), ("usual", 42.0, None, None)]
    assert heard[1]["slow_updates"] == 2 and "slow_updates" not in heard[0]


def test_slow_updates_say_how_slow() -> None:
    """The last update's time, the usual time and how often it updates,
    each when known (rule NOTE-08)."""
    from custom_components.latency_sentinel.alerts import slow_words

    assert slow_words("TP-Link Router", 41.0, 5.4, 30.0) == (
        "TP-Link Router updates are slow. The last took 41.0 seconds; they usually take 5.4, every 30 seconds.")
    assert slow_words("TP-Link Router", 41.0, None, 30.0) == (
        "TP-Link Router updates are slow. The last took 41.0 seconds, longer than its 30-second interval.")
    assert slow_words("Weather", 12.5, 3.0, None) == "Weather updates are slow. The last took 12.5 seconds; they usually take 3.0."
    assert slow_words("Weather", 12.5, None, None) == "Weather updates are slow. The last took 12.5 seconds."
    assert slow_words("Weather", None, None, None) == "Weather updates are slow."
    assert slow_words("Printer", 0.75, 0.3, 0.5) == "Printer updates are slow. The last took 0.75 seconds; they usually take 0.30, every 0.50 seconds."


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
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [e["seconds"] for e in heard] == [1.5]
    diagnostics = await async_get_config_entry_diagnostics(hass, loaded_entry)
    assert diagnostics["alerts"]["fired_since_start"] == {"home_assistant_latency": 1}


# ---------------------------------------------------------------- speaking


def _speaking(hass: HomeAssistant) -> list[tuple[str, dict]]:
    """What was asked of the speakers, as Home Assistant's services."""
    said: list[tuple[str, dict]] = []

    async def heard(call) -> None:
        said.append((f"{call.domain}.{call.service}", dict(call.data)))

    hass.services.async_register("assist_satellite", "announce", heard)
    hass.services.async_register("tts", "speak", heard)
    return said


def _voiced(hass: HomeAssistant, **settings) -> Alerts:
    alerts = _alerts(hass, home_assistant_latency={"event": True, "voice": True})
    alerts.settings.update({"speakers": ["assist_satellite.hall", "media_player.kitchen"], "quiet_from": "00:00",
                            "quiet_to": "00:00", **settings})
    return alerts


async def test_an_alert_is_spoken_on_each_speaker_ticked(hass: HomeAssistant) -> None:
    """A voice assistant announces it; a speaker says it with the engine
    chosen, or the first there is (rule NOTE-06)."""
    hass.states.async_set("tts.cloud", "unknown", {"friendly_name": "Cloud"})
    hass.states.async_set("tts.piper", "unknown", {"friendly_name": "Piper"})
    said = _speaking(hass)
    alerts = _voiced(hass)
    events = _heard(hass, "home_assistant_latency")
    alerts.stall(SimpleNamespace(seconds=3.14, seen_by="watchdog", cause=Cause("hue", None, (), 1)))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(events) == 1
    words = "Home Assistant froze for 3.1 seconds, caused by hue."
    assert sorted(said) == [
        ("assist_satellite.announce", {"entity_id": "assist_satellite.hall", "message": words}),
        ("tts.speak", {"entity_id": "tts.cloud", "media_player_entity_id": "media_player.kitchen", "message": words}),
    ]
    said.clear()
    alerts.settings["speak_with"] = "tts.piper"
    alerts.stall(SimpleNamespace(seconds=3.14, seen_by="watchdog", cause=Cause("hue", None, (), 1)))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [data["entity_id"] for service, data in said if service == "tts.speak"] == ["tts.piper"]
    assert alerts.spoken == {"home_assistant_latency": 2}


async def test_with_no_engine_only_voice_assistants_speak(hass: HomeAssistant) -> None:
    said = _speaking(hass)
    alerts = _voiced(hass)
    alerts.stall(SimpleNamespace(seconds=3.0, seen_by="watchdog", cause=Cause(None, None, (), 1)))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert said == [("assist_satellite.announce", {"entity_id": "assist_satellite.hall",
                                                    "message": "Home Assistant froze for 3.0 seconds."})]


async def test_voice_has_its_own_threshold(hass: HomeAssistant) -> None:
    said = _speaking(hass)
    alerts = _voiced(hass)
    events = _heard(hass, "home_assistant_latency")
    alerts.stall(SimpleNamespace(seconds=1.5, seen_by="watchdog", cause=Cause(None, None, (), 1)))
    await hass.async_block_till_done(wait_background_tasks=True)
    # Over the event's 1 s, under the voice's 3 s.
    assert len(events) == 1 and said == []


async def test_quiet_hours_keep_voice_quiet_and_not_events(hass: HomeAssistant) -> None:
    said = _speaking(hass)
    now = dt_util.now()
    alerts = _voiced(hass, quiet_from=(now - timedelta(hours=1)).strftime("%H:%M"),
                     quiet_to=(now + timedelta(hours=1)).strftime("%H:%M"))
    events = _heard(hass, "home_assistant_latency")
    alerts.stall(SimpleNamespace(seconds=4.0, seen_by="watchdog", cause=Cause(None, None, (), 1)))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(events) == 1 and said == []


@pytest.mark.parametrize(("at", "expected"), [("21:59", False), ("22:00", True), ("03:00", True), ("07:00", False)])
def test_quiet_hours_across_midnight(at: str, expected: bool) -> None:
    hour, minute = (int(part) for part in at.split(":"))
    assert quiet(datetime(2026, 12, 19, hour, minute), "22:00", "07:00") is expected
    assert quiet(datetime(2026, 12, 19, hour, minute), "07:00", "07:00") is False


async def test_a_kind_is_spoken_at_most_once_in_the_minutes_chosen(hass: HomeAssistant, monkeypatch) -> None:
    """With a limit, those held back are counted into the next (rule
    NOTE-06)."""
    said = _speaking(hass)
    clock = [1000.0]
    monkeypatch.setattr("custom_components.latency_sentinel.alerts.time.monotonic", lambda: clock[0])
    alerts = _voiced(hass, speakers=["assist_satellite.hall"], speak_every_minutes=10)
    stall = SimpleNamespace(seconds=4.0, seen_by="watchdog", cause=Cause(None, None, (), 1))
    alerts.stall(stall)
    await hass.async_block_till_done(wait_background_tasks=True)
    for _ in range(2):
        alerts.stall(stall)
    clock[0] += 601
    alerts.stall(stall)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [data["message"] for _, data in said] == [
        "Home Assistant froze for 4.0 seconds.",
        "Home Assistant froze for 4.0 seconds. And 2 more since.",
    ]


async def test_a_storm_is_said_one_at_a_time(hass: HomeAssistant) -> None:
    """With no limit, 2,000 slow answers at once are not 2,000
    announcements: what comes while one is spoken waits, and the newest is
    said with how many more (rule NOTE-06). Every event still fires."""
    gate = asyncio.Event()
    said: list[str] = []

    async def slow(call) -> None:
        said.append(call.data["message"])
        await gate.wait()

    hass.services.async_register("assist_satellite", "announce", slow)
    hass.states.async_set("light.sink", "on", {"friendly_name": "Sink light"})
    alerts = _alerts(hass, device_latency={"event": True, "voice": True})
    alerts.settings.update(speakers=["assist_satellite.hall"], quiet_from="00:00", quiet_to="00:00")
    events = _heard(hass, "device_latency")
    for _ in range(2000):
        alerts.answer(_answer(4000))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert said == ["Sink light took 4.0 seconds."]
    gate.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert said == ["Sink light took 4.0 seconds.", "Sink light took 4.0 seconds. And 1998 more since."]
    assert len(events) == 2000


async def test_a_speaker_that_never_answers_is_given_up_on(hass: HomeAssistant, monkeypatch) -> None:
    monkeypatch.setattr("custom_components.latency_sentinel.alerts.SPEAK_TIMEOUT_SECONDS", 0.05)

    async def hang(call) -> None:
        await asyncio.Event().wait()

    hass.services.async_register("assist_satellite", "announce", hang)
    alerts = _voiced(hass, speakers=["assist_satellite.hall"])
    for _ in range(50):
        alerts.stall(SimpleNamespace(seconds=4.0, seen_by="watchdog", cause=Cause(None, None, (), 1)))
    await asyncio.sleep(0.3)
    await hass.async_block_till_done(wait_background_tasks=True)
    # The first, then the 49 that waited, said as one: both given up on.
    assert alerts.spoken_failed == 2 and not alerts._speaking


async def test_never_spoken_while_home_assistant_goes_down(hass: HomeAssistant) -> None:
    said = _speaking(hass)
    alerts = _voiced(hass, speakers=["assist_satellite.hall"], suppress_restarts=False)
    events = _heard(hass, "home_assistant_latency")
    hass.set_state(CoreState.stopping)
    alerts.stall(SimpleNamespace(seconds=9.0, seen_by="watchdog", cause=Cause(None, None, (), 1)))
    hass.set_state(CoreState.running)
    await hass.async_block_till_done(wait_background_tasks=True)
    # The box unticked lets the event through, never the voice.
    assert len(events) == 1 and said == []


async def test_one_answer_is_said_once(hass: HomeAssistant) -> None:
    """Device and Combined both passing for one answer are one sentence,
    and both events (rule NOTE-06)."""
    said = _speaking(hass)
    hass.states.async_set("light.sink", "on", {"friendly_name": "Sink Lights"})
    alerts = _alerts(hass, device_latency={"event": True, "voice": True}, combined_latency={"event": True, "voice": True})
    alerts.settings.update(speakers=["assist_satellite.hall"], quiet_from="00:00", quiet_to="00:00")
    device, combined = _heard(hass, "device_latency"), _heard(hass, "combined_latency")
    alerts.answer(_answer(6100, home_ms=100))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [data["message"] for _, data in said] == ["Sink Lights took 6.2 seconds, 6.1 of it the device."]
    assert len(device) == len(combined) == 1


async def test_a_called_script_is_told_through_its_caller(hass: HomeAssistant) -> None:
    alerts = _alerts(hass, automations_delayed={"event": True})
    alerts.normals["automations_delayed"]["script.inner"] = normals.fit(LIGHT)
    heard = _heard(hass, "automations_delayed")
    for entity_id, called_by in (("script.inner", "automation.hall"), ("automation.hall", None)):
        alerts.run(SimpleNamespace(entity_id=entity_id, name=entity_id, own_seconds=4.0, delayed_by=[], delaying=[],
                                   held=[], called_by=called_by))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [e["entity_id"] for e in heard] == ["automation.hall"]


async def test_a_backup_never_said_to_end_stops_holding_alerts(hass: HomeAssistant, monkeypatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr("custom_components.latency_sentinel.alerts.time.monotonic", lambda: clock[0])
    alerts = _alerts(hass)
    alerts.backing_up = True
    assert alerts.backing_up
    clock[0] += 2 * 3600 + 1
    assert not alerts.backing_up


async def test_its_own_speaking_is_never_told(hass: HomeAssistant) -> None:
    """A speaker's commands and answers just after Latency Sentinel spoke
    on it are its own announcement's: never told, or one alert would set
    off the next."""
    hass.states.async_set("tts.cloud", "unknown", {})
    _speaking(hass)
    alerts = _voiced(hass, speakers=["media_player.kitchen"])
    alerts.settings["kinds"]["command_latency"].update(event=True)
    commands = _heard(hass, "command_latency")
    alerts.stall(SimpleNamespace(seconds=4.0, seen_by="watchdog", cause=Cause(None, None, (), 1)))
    await hass.async_block_till_done(wait_background_tasks=True)
    alerts.command(SimpleNamespace(entity_id="media_player.kitchen", held_ms=12800, held_by="esphome", who=""))
    alerts.command(SimpleNamespace(entity_id="light.porch", held_ms=1500, held_by="hue", who="person"))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [e["entity_id"] for e in commands] == ["light.porch"]


async def test_a_speaker_that_fails_never_stops_the_watch(hass: HomeAssistant) -> None:
    async def broken(call) -> None:
        raise RuntimeError("offline")

    hass.services.async_register("assist_satellite", "announce", broken)
    alerts = _voiced(hass, speakers=["assist_satellite.hall"])
    alerts.stall(SimpleNamespace(seconds=4.0, seen_by="watchdog", cause=Cause(None, None, (), 1)))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert alerts.spoken_failed == 1


async def test_the_test_alert_says_each_speakers_result(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Send Test Alert speaks whatever On and the quiet hours say, fires
    its own event, and answers for each speaker (rule NOTE-07)."""
    said = _speaking(hass)
    hass.states.async_set("assist_satellite.hall", "idle", {"friendly_name": "Hall voice"})
    hass.states.async_set("media_player.kitchen", "idle", {"friendly_name": "Kitchen speaker"})
    watch = loaded_entry.runtime_data
    chosen = announcements.defaults()
    chosen.update(speakers=["assist_satellite.hall", "media_player.kitchen"], quiet_from="00:00", quiet_to="23:59")
    watch.alerts.settings = chosen
    tests = _heard(hass, "test")
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "latency_sentinel/announcements/test"})
    reply = await client.receive_json()
    assert reply["success"], reply
    assert reply["result"]["speakers"] == [
        {"entity_id": "assist_satellite.hall", "name": "Hall voice", "spoke": True, "why": None},
        {"entity_id": "media_player.kitchen", "name": "Kitchen speaker", "spoke": False, "why": "no text-to-speech engine"},
    ]
    assert said == [("assist_satellite.announce", {"entity_id": "assist_satellite.hall",
                                                    "message": "This is a test alert from Latency Sentinel."})]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert tests == [{"speakers": ["assist_satellite.hall", "media_player.kitchen"], "engine": ""}]
    # A test is never counted as a failed alert, nor as spoken.
    assert watch.alerts.spoken_failed == 0 and watch.alerts.spoken == {}


@pytest.mark.parametrize(("integration", "words"), [
    ("python", "Home Assistant froze for 0.40 seconds, caused by Python garbage collection."),
    ("many", "Home Assistant froze for 0.40 seconds, caused by many sources."),
    ("homeassistant", "Home Assistant froze for 0.40 seconds, caused by Home Assistant."),
    ("usgs_earthquakes_feed", "Home Assistant froze for 0.40 seconds, caused by usgs earthquakes feed."),
    ("unknown", "Home Assistant froze for 0.40 seconds."),
    (None, "Home Assistant froze for 0.40 seconds."),
])
async def test_each_cause_is_said_in_words(hass: HomeAssistant, integration, words: str) -> None:
    """A cause that is no integration is said as the dashboard says it,
    never by its code; one not loaded, in words (rule NOTE-06)."""
    said = _speaking(hass)
    alerts = _voiced(hass, speakers=["assist_satellite.hall"])
    alerts.settings["kinds"]["home_assistant_latency"]["voice_over"] = 0.1
    alerts.stall(SimpleNamespace(seconds=0.4, seen_by="watchdog", cause=Cause(integration, None, (), 1)))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [data["message"] for _, data in said] == [words]


async def test_a_loaded_integration_is_said_by_its_name(hass: HomeAssistant, loaded_entry) -> None:
    said = _speaking(hass)
    alerts = _voiced(hass, speakers=["assist_satellite.hall"])
    alerts.stall(SimpleNamespace(seconds=4.0, seen_by="watchdog", cause=Cause("latency_sentinel", None, (), 1)))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [data["message"] for _, data in said] == ["Home Assistant froze for 4.0 seconds, caused by Latency Sentinel."]


async def test_an_update_with_no_name_is_said_by_its_integration(hass: HomeAssistant) -> None:
    """A router's updates carry no name of their own: its integration's is
    said, and sent in the event."""
    said = _speaking(hass)
    alerts = _voiced(hass, speakers=["assist_satellite.hall"])
    alerts.settings["kinds"]["slow_updates"].update(event=True, voice=True)
    heard = _heard(hass, "slow_updates")
    alerts.update(True, "tplink_router", "", 37.4, None, 30.0)
    alerts.update(False, "tplink_router", "", 37.4, None, slow_updates=1)
    await hass.async_block_till_done(wait_background_tasks=True)
    # Back to the usual pace is an event, never said aloud (rule NOTE-08).
    assert [data["message"] for _, data in said] == [
        "tplink router updates are slow. The last took 37.4 seconds, longer than its 30-second interval.",
    ]
    assert [e["name"] for e in heard] == ["tplink router", "tplink router"]


async def test_a_device_that_took_all_the_time_is_said_simply(hass: HomeAssistant) -> None:
    """Where Home Assistant's part is too small to say, the device's time
    is not said twice."""
    said = _speaking(hass)
    hass.states.async_set("light.sink", "on", {"friendly_name": "Sink Lights"})
    alerts = _alerts(hass, device_latency={"voice": True}, combined_latency={"voice": True})
    alerts.settings.update(speakers=["assist_satellite.hall"], quiet_from="00:00", quiet_to="00:00")
    alerts.answer(_answer(6200, home_ms=0))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [data["message"] for _, data in said] == ["Sink Lights took 6.2 seconds."]
