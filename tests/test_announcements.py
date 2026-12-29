# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_announcements.py, Version: 1.5.1 (2026-12-29)

"""What the user chooses to be told: kept beside the other settings,
read and saved from the dashboard without setting Latency Sentinel up
again, and each choice's count yesterday (rules NOTE-01, NOTE-02,
NOTE-03, NOTE-04)."""

from __future__ import annotations

import json
import sqlite3
from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.latency_sentinel import announcements
from custom_components.latency_sentinel.const import CONF_STORAGE_WRITE_MINUTES
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics


def test_everything_starts_off() -> None:
    chosen = announcements.settings({})
    assert chosen["on"] is False and chosen["speakers"] == []
    # Restarts and backups are left out unless the user says otherwise.
    assert chosen["suppress_restarts"] is True and chosen["suppress_backups"] is True
    assert (chosen["quiet_from"], chosen["quiet_to"]) == ("22:00", "07:00")
    assert list(chosen["kinds"]) == list(announcements.KIND_KEYS)
    assert not any(kind["event"] or kind["voice"] for kind in chosen["kinds"].values())
    assert chosen["kinds"]["home_assistant_latency"] == {
        "event": False, "event_over": 1.0, "voice": False, "voice_over": 3.0, "event_percent": None, "voice_percent": None,
    }
    assert chosen["kinds"]["slow_updates"]["event_over"] is None
    # The learned kinds start at their own alert floors, 0 % (rule NOTE-04).
    for key in ("device_latency", "combined_latency", "automations_delayed"):
        assert chosen["kinds"][key] == {
            "event": False, "event_over": None, "voice": False, "voice_over": None, "event_percent": 0.0, "voice_percent": 0.0,
        }


def test_kept_settings_are_read_over_the_defaults() -> None:
    """A kind no longer offered is dropped; one not yet kept starts off;
    a kind with no threshold never takes one; a learned kind's seconds
    kept by an earlier release are let go for 0 % (rule NOTE-04)."""
    kept = {announcements.CONF_ANNOUNCEMENTS: {
        "on": True,
        "kinds": {"home_assistant_latency": {"event": True, "event_over": 0.5}, "gone": {"event": True},
                  "slow_updates": {"event": True, "event_over": 9.0},
                  "device_latency": {"event": True, "event_over": 2.0, "voice": True, "voice_over": 5.0},
                  "automations_delayed": {"event": True, "event_percent": -15, "voice_percent": 40}},
    }}
    chosen = announcements.settings(kept)
    assert chosen["on"] is True
    assert chosen["kinds"]["home_assistant_latency"] == {
        "event": True, "event_over": 0.5, "voice": False, "voice_over": 3.0, "event_percent": None, "voice_percent": None,
    }
    assert "gone" not in chosen["kinds"]
    assert chosen["kinds"]["slow_updates"] == {
        "event": True, "event_over": None, "voice": False, "voice_over": None, "event_percent": None, "voice_percent": None,
    }
    assert chosen["kinds"]["device_latency"] == {
        "event": True, "event_over": None, "voice": True, "voice_over": None, "event_percent": 0.0, "voice_percent": 0.0,
    }
    assert chosen["kinds"]["automations_delayed"]["event_percent"] == -15
    assert chosen["kinds"]["automations_delayed"]["voice_percent"] == 40


def test_a_percentage_has_no_limit_but_the_floors() -> None:
    """Any number is taken; below -100 % reads as -100 % (rule NOTE-04)."""
    asked = announcements.defaults()
    asked["kinds"]["device_latency"]["event_percent"] = 2500
    asked["kinds"]["device_latency"]["voice_percent"] = -400
    chosen = announcements.checked(asked)
    assert chosen["kinds"]["device_latency"]["event_percent"] == 2500
    assert chosen["kinds"]["device_latency"]["voice_percent"] == -100


@pytest.mark.parametrize("change", [
    {"quiet_from": "25:00"},
    {"speakers": ["light.kitchen"]},
    {"suppress_backups": "yes"},
    {"kinds": {"home_assistant_latency": {"event": True, "event_over": 0, "voice": False, "voice_over": 3}}},
    {"kinds": {"home_assistant_latency": {"event": True, "event_over": 301, "voice": False, "voice_over": 3}}},
    {"kinds": {"device_latency": {"event": True, "event_over": None, "voice": False, "voice_over": None,
                                  "event_percent": "lots"}}},
])
def test_settings_out_of_range_are_refused(change: dict) -> None:
    asked = {**announcements.defaults(), **change}
    with pytest.raises(announcements.vol.Invalid):
        announcements.checked(asked)


async def _ask(hass: HomeAssistant, hass_ws_client, message: dict) -> dict:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(message)
    return await client.receive_json()


async def test_the_view_reads_the_settings_and_the_voice_assistants(
    hass: HomeAssistant, loaded_entry, hass_ws_client
) -> None:
    hass.states.async_set("media_player.kitchen", "idle", {"friendly_name": "Kitchen speaker", "supported_features": 1 << 20})
    hass.states.async_set("assist_satellite.hall", "idle", {"friendly_name": "Hall voice"})
    hass.states.async_set("light.porch", "on", {"friendly_name": "Porch"})
    reply = await _ask(hass, hass_ws_client, {"type": "latency_sentinel/announcements"})
    assert reply["success"], reply
    result = reply["result"]
    assert result["settings"] == announcements.defaults()
    assert result["kinds"] == list(announcements.KIND_KEYS)
    assert result["voice_assistants"] == [
        {"entity_id": "assist_satellite.hall", "name": "Hall voice"},
        {"entity_id": "media_player.kitchen", "name": "Kitchen speaker"},
    ]
    assert result["counted_day"] == (dt_util.now().date() - timedelta(days=1)).isoformat()
    assert set(result["counts"]) == set(announcements.KIND_KEYS)


async def test_a_change_is_kept_without_setting_up_again(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Kept in the entry's options beside the others, and Latency
    Sentinel keeps running as it was: no read of the day back, no
    monitoring stopped (rule NOTE-01)."""
    watch = loaded_entry.runtime_data
    asked = announcements.defaults()
    asked["on"] = True
    asked["speakers"] = ["media_player.kitchen", "assist_satellite.hall"]
    asked["suppress_backups"] = False
    asked["kinds"]["device_latency"].update(event=True, event_percent=10)
    reply = await _ask(hass, hass_ws_client, {"type": "latency_sentinel/announcements/save", "settings": asked})
    await hass.async_block_till_done()
    assert reply["success"], reply
    assert loaded_entry.runtime_data is watch and watch.monitoring
    kept = loaded_entry.options[announcements.CONF_ANNOUNCEMENTS]
    assert kept["on"] is True and kept["speakers"] == ["media_player.kitchen", "assist_satellite.hall"]
    assert kept["suppress_backups"] is False and kept["suppress_restarts"] is True
    assert kept["kinds"]["device_latency"]["event_percent"] == 10
    # The running alerts take it at once (rule NOTE-05).
    assert watch.alerts.settings == kept
    assert reply["result"]["settings"] == kept
    diagnostics = await async_get_config_entry_diagnostics(hass, loaded_entry)
    assert diagnostics["announcements"] == kept


async def test_a_refused_change_keeps_nothing(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    asked = announcements.defaults()
    asked["kinds"]["home_assistant_latency"]["voice_over"] = 0
    reply = await _ask(hass, hass_ws_client, {"type": "latency_sentinel/announcements/save", "settings": asked})
    assert not reply["success"] and reply["error"]["code"] == "invalid"
    assert announcements.CONF_ANNOUNCEMENTS not in loaded_entry.options


async def test_the_settings_screen_keeps_the_announcements(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Saving the other settings leaves the announcements as they are,
    and the running watch takes those (rule CFG-05)."""
    asked = announcements.defaults()
    asked["on"] = True
    await _ask(hass, hass_ws_client, {"type": "latency_sentinel/announcements/save", "settings": asked})
    watch = loaded_entry.runtime_data
    result = await hass.config_entries.options.async_init(loaded_entry.entry_id)
    await hass.config_entries.options.async_configure(result["flow_id"], {CONF_STORAGE_WRITE_MINUTES: 12})
    await hass.async_block_till_done()
    assert loaded_entry.options[announcements.CONF_ANNOUNCEMENTS]["on"] is True
    assert loaded_entry.runtime_data is watch
    assert loaded_entry.runtime_data.save_minutes == 12


async def test_each_choice_is_counted_on_yesterdays_rows(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Yesterday's stalls, commands, device answers, runs and events,
    counted at the thresholds chosen (rule NOTE-03). Command Latency is
    the time Home Assistant held the command; a wait for the workers and
    a stall while starting are not freezes told."""
    watch = loaded_entry.runtime_data
    day = (dt_util.now().date() - timedelta(days=1)).isoformat()
    noon = dt_util.as_utc(dt_util.start_of_local_day() - timedelta(hours=12))
    at = lambda seconds: (noon + timedelta(seconds=seconds)).isoformat()  # noqa: E731
    connection = sqlite3.connect(watch.database.path)
    with connection:
        for ended, seconds, start_up, seen_by in (
            (10, 0.4, 0, "watchdog"), (100, 1.2, 0, "watchdog"), (200, 3.5, 0, "watchdog"),
            (300, 9.0, 1, "watchdog"), (400, 9.0, 0, "workers"),
        ):
            connection.execute(
                "INSERT INTO stalls (local_date, ended_utc, seconds, during_start_up, seen_by, integration,"
                " where_lines, snapshots) VALUES (?, ?, ?, ?, ?, 'hue', '[]', 1)", (day, at(ended), seconds, start_up, seen_by))
        for total, held in ((500, 0), (6000, 1500), (9000, 3200)):
            connection.execute(
                "INSERT INTO commands (local_date, sent_utc, entity_id, device_id, integration, service, sent_by,"
                " total_ms, turn_ms, running_ms, held_ms, held_by, failed)"
                " VALUES (?, ?, 'light.porch', 'd1', 'hue', 'light.turn_on', 'person', ?, 0, 0, ?, 'hue', 0)",
                (day, at(0), total, held))
        # A run whose own step froze Home Assistant for 1.4 s.
        connection.execute(
            "INSERT INTO automation_runs (local_date, entity_id, name, started_utc, own_seconds, stalled,"
            " conditions_seconds, actions_seconds, waiting_seconds, delayed_by, delaying, held)"
            " VALUES (?, 'automation.a', 'A', ?, 2.0, 1, 0, 0, 0, '[]', '[\"python\"]', ?)",
            (day, at(5), json.dumps([{"by": "python", "seconds": 1.4, "caused": True},
                                      {"by": "hue", "seconds": 4.0, "caused": False}])))
        for kind in ("updates_slow", "updates_slow", "updates_usual_pace", "updates_failing", "recorder_behind"):
            connection.execute("INSERT INTO events (local_date, at_utc, kind, subject, detail) VALUES (?, ?, ?, '', '')",
                               (day, at(0), kind))
    connection.close()
    reply = await _ask(hass, hass_ws_client, {"type": "latency_sentinel/announcements"})
    counts = reply["result"]["counts"]
    # Each out of the times judged (rule NOTE-03): a stall while starting
    # is left out with the box ticked, a wait for the workers always.
    assert counts["home_assistant_latency"] == {"event": 2, "voice": 1, "of": 3}
    assert counts["command_latency"] == {"event": 2, "voice": 1, "of": 3}
    assert counts["automations_delaying"] == {"event": 1, "voice": 0, "of": 1}
    # Updates turning slow and back as events, only turning slow spoken
    # (rule NOTE-08); never failing ones or the recorder.
    assert counts["slow_updates"] == {"event": 3, "voice": 2, "of": None}
    # With no normal yet, nothing learned is counted.
    assert counts["device_latency"]["event"] == 0 and counts["device_latency"]["range"] is None
    # A lower threshold, saved, is counted at once.
    asked = announcements.defaults()
    asked["kinds"]["home_assistant_latency"]["event_over"] = 0.3
    asked["suppress_restarts"] = False
    reply = await _ask(hass, hass_ws_client, {"type": "latency_sentinel/announcements/save", "settings": asked})
    assert reply["result"]["counts"]["home_assistant_latency"] == {"event": 4, "voice": 2, "of": 4}
    assert json.dumps(reply["result"]["counts"])


async def test_yesterdays_range_is_yesterdays_and_a_press_is_no_normal(
    hass: HomeAssistant, loaded_entry, hass_ws_client
) -> None:
    """A fan used twice yesterday is judged by its week. Two answers so
    late that someone may have pressed the switch neither set its floor
    nor are told as what devices took yesterday (rules NOTE-04,
    LOOP-17)."""
    watch = loaded_entry.runtime_data
    midnight = dt_util.start_of_local_day()
    connection = sqlite3.connect(watch.database.path)
    with connection:
        for days, times in ((1, [240, 230]), (4, [200, 210, 190, 205, 195, 215, 185, 220, 200, 10190, 41122])):
            at = midnight - timedelta(days=days) + timedelta(hours=12)
            for index, device in enumerate(times):
                connection.execute(
                    "INSERT INTO answers (local_date, sent_utc, entity_id, device_id, integration, service, outcome,"
                    " sent_by, home_ms, device_ms, held_by, from_set_message, upstream_down, late, told)"
                    " VALUES (?, ?, 'switch.fan', 'd1', 'mqtt', 'switch.turn_on', 'confirmed', 'person', 1, ?, '', 1,"
                    " '', ?, 0)",
                    (at.date().isoformat(), dt_util.as_utc(at + timedelta(minutes=index)).isoformat(), device,
                     int(device > 5000)))
    connection.close()
    await watch.async_learn_normals(write_first=False)
    fan = watch.alerts.normals["device_latency"]["switch.fan"]
    assert fan.high == 0.24 and fan.floor < 1
    reply = await _ask(hass, hass_ws_client, {"type": "latency_sentinel/announcements"})
    assert reply["result"]["counts"]["device_latency"]["range"] == [0.23, 0.24]
    assert reply["result"]["counts"]["combined_latency"]["range"] == [0.231, 0.241]


async def test_a_learned_kind_is_counted_against_each_alert_floor(
    hass: HomeAssistant, loaded_entry, hass_ws_client
) -> None:
    """Each device against its own normal from yesterday: the odd times
    stand out and are listed by name, and the percentage chosen moves
    each alert floor, counted again when saved (rule NOTE-04)."""
    watch = loaded_entry.runtime_data
    hass.states.async_set("light.sink", "on", {"friendly_name": "Sink light"})
    day = (dt_util.now().date() - timedelta(days=1)).isoformat()
    noon = dt_util.as_utc(dt_util.start_of_local_day() - timedelta(hours=12))
    light = [180, 190, 200, 210, 220, 190, 200, 210, 185, 205, 195, 215, 3850, 9430]
    blind = [2100, 2200, 2300, 2150, 2250, 2200, 2180, 2220, 2160, 2240]
    connection = sqlite3.connect(watch.database.path)
    with connection:
        for entity, times in (("light.sink", light), ("cover.blind", blind)):
            for index, device in enumerate(times):
                connection.execute(
                    "INSERT INTO answers (local_date, sent_utc, entity_id, device_id, integration, service, outcome,"
                    " sent_by, home_ms, device_ms, held_by, from_set_message, upstream_down, late, told)"
                    " VALUES (?, ?, ?, 'd1', 'hue', 'light.turn_on', 'confirmed', 'person', 1, ?, '', 1, '', 0, 0)",
                    (day, (noon + timedelta(seconds=index)).isoformat(), entity, device))
    connection.close()
    await watch.async_learn_normals(write_first=False)
    assert watch.alerts.normals_from == day
    reply = await _ask(hass, hass_ws_client, {"type": "latency_sentinel/announcements"})
    device = reply["result"]["counts"]["device_latency"]
    assert device["event"] == 2 and device["voice"] == 2 and device["of"] == 24
    assert [(item["name"], item["seconds"]) for item in device["stood_out"]] == [("Sink light", 9.43), ("Sink light", 3.85)]
    assert device["range"] == [0.18, 2.3] and device["with_normal"] == 2
    # Raised far enough, even the odd ones pass.
    asked = announcements.defaults()
    asked["kinds"]["device_latency"]["event_percent"] = 5000
    reply = await _ask(hass, hass_ws_client, {"type": "latency_sentinel/announcements/save", "settings": asked})
    assert reply["result"]["counts"]["device_latency"]["event"] == 0
    assert reply["result"]["counts"]["device_latency"]["voice"] == 2


async def test_the_spoken_count_leaves_out_the_quiet_hours(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """What would have fallen in the quiet hours would never have been
    said: counted as an event, not as spoken (rule NOTE-06)."""
    watch = loaded_entry.runtime_data
    day = (dt_util.now().date() - timedelta(days=1)).isoformat()
    start = dt_util.start_of_local_day() - timedelta(days=1)
    connection = sqlite3.connect(watch.database.path)
    with connection:
        for hour in (3, 12, 23):
            connection.execute(
                "INSERT INTO stalls (local_date, ended_utc, seconds, during_start_up, seen_by, integration,"
                " where_lines, snapshots) VALUES (?, ?, 5.0, 0, 'watchdog', 'hue', '[]', 1)",
                (day, dt_util.as_utc(start + timedelta(hours=hour)).isoformat()))
    connection.close()
    reply = await _ask(hass, hass_ws_client, {"type": "latency_sentinel/announcements"})
    assert reply["result"]["counts"]["home_assistant_latency"] == {"event": 3, "voice": 1, "of": 3}


@pytest.mark.parametrize("change", [
    {"speakers": [f"media_player.speaker_{n}" for n in range(51)]},
    {"kinds": {"device_latency": {"event": True, "event_over": None, "voice": False, "voice_over": None,
                                  "event_percent": True}}},
])
def test_more_refused(change: dict) -> None:
    """No more than 50 speakers; true or false is not a percentage."""
    asked = {**announcements.defaults(), **change}
    with pytest.raises(announcements.vol.Invalid):
        announcements.checked(asked)


def test_a_speaker_ticked_twice_is_kept_once() -> None:
    asked = {**announcements.defaults(), "speakers": ["media_player.a", "media_player.a", "media_player.b"]}
    assert announcements.checked(asked)["speakers"] == ["media_player.a", "media_player.b"]


async def test_what_can_speak_is_listed_with_two_alike_told_apart(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Voice assistants, and media players that take announcements; a
    television that only plays media is left out. Two of one name get
    their area, or their entity where they have none (rule NOTE-02)."""
    from homeassistant.helpers import area_registry as ar  # noqa: PLC0415
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

    announce, play = 1 << 20, 1 << 9
    lounge = ar.async_get(hass).async_create("Lounge")
    entities = er.async_get(hass)
    for object_id in ("lounge_speaker", "office_speaker"):
        entities.async_get_or_create("media_player", "demo", object_id, suggested_object_id=object_id)
    entities.async_update_entity("media_player.lounge_speaker", area_id=lounge.id)
    hass.states.async_set("media_player.lounge_speaker", "idle", {"friendly_name": "Speaker", "supported_features": announce})
    hass.states.async_set("media_player.office_speaker", "idle", {"friendly_name": "Speaker", "supported_features": announce})
    hass.states.async_set("media_player.tv", "idle", {"friendly_name": "TV", "supported_features": play})
    hass.states.async_set("assist_satellite.hall", "idle", {"friendly_name": "Hall voice"})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "latency_sentinel/announcements"})
    reply = (await client.receive_json())["result"]
    assert [(one["entity_id"], one["name"]) for one in reply["voice_assistants"]] == [
        ("assist_satellite.hall", "Hall voice"),
        ("media_player.lounge_speaker", "Speaker (Lounge)"),
        ("media_player.office_speaker", "Speaker (office_speaker)"),
    ]
    assert reply["device_sentinel"]["ready"] is False
