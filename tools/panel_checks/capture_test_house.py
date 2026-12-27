# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tools/panel_checks/capture_test_house.py, Version: 0.1.5 (2026-12-27)

"""Capture the dashboard's replies from a made-up test house.

Kept here rather than under tests/, so the suite never collects it.
Copy it into tests/, run it with pytest, and delete the copy; it writes
payloads.json beside the checks. Every name in it is an integration's
own or one made up here, so the file carries nothing from a real house
(rule CODE-13).

The houses:
- full: stalls of every kind and length today, two while starting, a
  run two stalls fell in, and three things that happened; with stalls
  yesterday, five days ago and ten days ago, so each period differs.
  Device Sentinel's answers for two devices, one of them held by a
  stall, one late, one unanswered, one failed and one kept before where
  a stall held it was known; and the commands kept, three to the porch
  light and two to an attic fan Device Sentinel does not time. Captured
  for every period.
- busy: 1,500 stalls over the last three days, for the list shown so
  many at a time. Captured for the last 7 days.
- empty: a day with nothing yet, and the own cost still measuring.
- paused: the full house with automation timing paused by the budget.
- off: Monitoring switched off.
"""

import json
import random
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from homeassistant.core import CoreState, HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.latency_sentinel import commands, device_states, events, figures, floods, responses, updates
from custom_components.latency_sentinel.automations import AutomationRun, Step
from custom_components.latency_sentinel.commands import KeptCommand
from custom_components.latency_sentinel.cause import (
    ANOTHER_THREAD,
    SEEN_BY_QUEUE,
    SEEN_BY_WORKERS,
    UNKNOWN,
    Cause,
    memory_cleared,
    piled_up,
    workers_busy,
)
from custom_components.latency_sentinel.const import AUTOMATIONS_PAUSED
from custom_components.latency_sentinel.database import Batch, StoredStall
from custom_components.latency_sentinel.figures import DAYS_KEPT, PERIODS
from custom_components.latency_sentinel.responses import Answer, ResponseDay

# Run from tests/, so the repository root is one level up.
OUT = Path(__file__).resolve().parents[1] / "tools" / "panel_checks" / "payloads.json"


def _cause(domain: str, library: str | None = None) -> Cause:
    # Its own line nearest the event loop says what it was doing (rule CAUSE-02).
    return Cause(domain, library, (f"homeassistant/components/{domain}/coordinator.py:10 in _async_update_data",), 3)


async def _ask(client, message: dict) -> dict:
    await client.send_json_auto_id(message)
    reply = await client.receive_json()
    assert reply["success"], reply
    return reply["result"]


async def _replies(hass: HomeAssistant, hass_ws_client, periods=("today",), days=False) -> dict:
    client = await hass_ws_client(hass)
    replies = {
        "status": await _ask(client, {"type": "latency_sentinel/status"}),
        "periods": {
            period: await _ask(client, {"type": "latency_sentinel/period", "period": period})
            for period in periods
            if period != "day"
        },
    }
    if days:
        # Each earlier day kept, as Back and Forward ask for it, under
        # "day:" and its date.
        today = dt_util.now().date()
        for back in range(1, DAYS_KEPT):
            day = (today - timedelta(days=back)).isoformat()
            replies["periods"][f"day:{day}"] = await _ask(
                client, {"type": "latency_sentinel/period", "period": "day", "day": day}
            )
    # The Automations view's reply for each period captured, and each
    # listed stall in full for Details (rules DASH-17, DASH-18).
    replies["automations"] = {}
    replies["stalls"] = {}
    # The Devices view's reply for each period, and each device's answers
    # under the period and the device (rule DASH-20).
    replies["devices"] = {}
    replies["device_answers"] = {}
    for key, reply in replies["periods"].items():
        asked = {"period": "day", "day": key[4:]} if key.startswith("day:") else {"period": key}
        replies["automations"][key] = await _ask(client, {"type": "latency_sentinel/automations", **asked})
        replies["devices"][key] = await _ask(client, {"type": "latency_sentinel/devices", **asked})
        for device in replies["devices"][key]["devices"]:
            replies["device_answers"][f"{key}|{device['device']}"] = await _ask(
                client, {"type": "latency_sentinel/device_answers", "device": device["device"], **asked}
            )
        for row in reply["rows"]:
            if str(row[0]) not in replies["stalls"]:
                replies["stalls"][str(row[0])] = await _ask(client, {"type": "latency_sentinel/stall", "ended": row[0]})
    # Each coloured line that opens, in full (rule DASH-28).
    replies["lines"] = {}
    for reply in replies["periods"].values():
        for event in reply["events"]:
            if event.get("opens"):
                replies["lines"][f"{event['at']}|{event['kind']}"] = await _ask(
                    client, {"type": "latency_sentinel/line", "at": event["at"], "kind": event["kind"]}
                )
    # The Announcements view's reply (rule NOTE-02).
    replies["announcements"] = await _ask(client, {"type": "latency_sentinel/announcements"})
    # The Settings page's reply (rule DASH-22).
    replies["settings"] = await _ask(client, {"type": "latency_sentinel/settings", "language": "en"})
    return replies


def _stored(ended, seconds: float, domain: str, library: str | None = None) -> StoredStall:
    return StoredStall(
        dt_util.as_local(ended).date().isoformat(), ended.isoformat(), seconds, False, "watchdog", domain, library,
        [f"{domain}/__init__.py:10 update"], 1, 0.1,
    )


async def _earlier_days(database) -> None:
    """Stalls yesterday, five days ago and ten days ago."""
    midnight = dt_util.as_utc(dt_util.start_of_local_day())
    await database.async_write(Batch([
        _stored(midnight - timedelta(hours=2), 0.44, "hue", "aiohue"),
        _stored(midnight - timedelta(hours=3), 1.10, "usgs_earthquakes_feed", "geojson"),
        _stored(midnight - timedelta(hours=20), 0.31, "mqtt"),
        _stored(midnight - timedelta(days=5, hours=-9), 0.52, "zha", "zigpy"),
        _stored(midnight - timedelta(days=5, hours=-10), 0.27, "hue", "aiohue"),
        _stored(midnight - timedelta(days=10, hours=-12), 0.66, "esphome"),
    ]))


async def _busy_days(database) -> None:
    """1,500 stalls spread over the last three days, the same each time."""
    pick = random.Random(7)
    now = dt_util.utcnow()
    causes = [("usgs_earthquakes_feed", "geojson"), ("hue", "aiohue"), ("mqtt", None), ("zha", "zigpy")]
    stalls = [
        _stored(now - timedelta(seconds=60 + i * 170), round(pick.uniform(0.2, 1.3), 3), *pick.choice(causes))
        for i in range(1500)
    ]
    await database.async_write(Batch(list(reversed(stalls))))


def _fill(hass: HomeAssistant, watch) -> None:
    """Stalls of every kind and length, a pile-up, three while starting (one from a
    cause also seen later), a run, and three things that happened."""
    hass.set_state(CoreState.starting)
    watch.record_stall(0.62, _cause("zha", "zigpy"))
    watch.record_stall(0.21, _cause("automation", "jinja2"))
    watch.record_stall(0.18, _cause("hue", "aiohue"))
    hass.set_state(CoreState.running)
    hass.states.async_set("light.porch", "on", {"friendly_name": "Porch light"})
    hass.states.async_set("geo_location.quake_1", "12", {"friendly_name": "Quake near Springfield"})
    hass.states.async_set("sensor.quakes_nearby", "2", {"friendly_name": "Quakes nearby"})
    # An automation with an id, as one made in the editor has.
    er.async_get(hass).async_get_or_create("automation", "automation", "quake_alert", suggested_object_id="quake_alert")
    hass.states.async_set("automation.quake_alert", "on", {"friendly_name": "Quake alert", "id": "quake_alert"})
    # Each step inside a stall, timed and sampled (rule CAUSE-11).
    timed = [(0, "state", "geo_location.quake_1", 0.62), (1, "template", "sensor.quakes_nearby", 0.55),
             (0, "state", "geo_location.quake_2", 0.31), (1, "template", "sensor.quakes_nearby", 0.27),
             (2, "state", "sensor.quakes_nearby", 0.02)]
    sampled = [(0, "not attributed", None, 0.1), (0, "state", "geo_location.quake_1", 0.6),
               (1, "template", "a template trigger", 0.5), (0, "automation", "automation.quake_alert", 0.05),
               (0, "script step", "Quake alert, step 2: notify.mobile_app_phone", 0.1),
               (1, "state", "sensor.quakes_nearby", 0.0022), (0, "garbage collection", None, 0.05),
               (0, "more: state", "1204", 0.03)]
    outlines = {1.42: (timed, "timed"), 0.996: (sampled, "sampled")}
    for seconds, cause in (
        (0.21, _cause("hue", "aiohue")),
        # What it was working on, an entity by its name (rule CAUSE-09).
        (0.35, replace(_cause("hue", "aiohue"), working_on="entity:light.porch")),
        (0.49, _cause("usgs_earthquakes_feed", "geojson")),
        (0.50, _cause("usgs_earthquakes_feed", "geojson")),
        (0.996, _cause("usgs_earthquakes_feed", "geojson")),
        (1.42, _cause("usgs_earthquakes_feed", "geojson")),
        (0.71, memory_cleared(0.71, 2)),
        (0.30, Cause("homeassistant", None, ("core.py:900 _run",), 2, "service:script.morning")),
        (0.25, ANOTHER_THREAD),
        (0.22, UNKNOWN),
    ):
        outline, mode = outlines.get(seconds, (None, None))
        watch.record_stall(seconds, cause, outline=outline, outline_mode=mode)
    # Every worker thread busy, most with one integration's jobs: listed,
    # never counted as a stall (rule LOOP-13).
    watch.record_stall(0.8, workers_busy([("zha", 40), ("google_drive", 20), ("unknown", 4)]),
                       seen_by=SEEN_BY_WORKERS, waiting_peak=12)
    # Work piling up, most of it one integration's (rule LOOP-12).
    watch.record_stall(0.33, piled_up([("mqtt", 412), ("event_loop", 30), ("library:aiohttp", 5)]),
                       seen_by=SEEN_BY_QUEUE, waiting_peak=447)
    # Stalls end at least a stall's length apart on a house; spread them
    # so each is found again by when it ended.
    for i, stall in enumerate(reversed(watch.today_stalls)):
        stall.ended -= timedelta(seconds=7 * i)
    # Garbage collection inside the longest feed stall (rule CAUSE-08).
    watch.today_stalls[[s.seconds for s in watch.today_stalls].index(1.42)].cleared_seconds = 0.58
    # A run the last two hue stalls fell in, as the automation watch keeps it.
    hue = [stall for stall in watch.today_stalls if stall.cause.integration == "hue"]
    started = hue[0].ended - timedelta(seconds=1)
    camera = Step("action/0/sequence/2", "script.take_video", 18.2, False, Step("sequence/2", "camera.record", 18.1))
    steps = [camera, Step("action/1", "light.turn_on", 0.4), Step("action/2", "step", 0.01, True)]
    run = AutomationRun(
        "automation.porch_lights", "Porch lights", started, 0.0003, 0.0002, 30.0, 0.0, 30.0, camera,
        normal_seconds=9.9, delayed_by=["hue"], slowest_steps=steps,
        # What set it off and the stall that held it, at its step (rule
        # AUTO-11): set off by motion, so felt (rule LOOP-18).
        trigger="state of binary_sensor.porch_motion",
        held=[{"by": "hue", "working_on": "entity:light.porch", "why": "reading the data it received", "seconds": 0.35,
               "step": "action/1 light.turn_on", "caused": False}],
    )
    calm = [
        AutomationRun("automation.hall", "Hall", started - timedelta(minutes=m), None, 0.0001, 0.003, 0.0, 0.003, None,
                      normal_seconds=0.004)
        for m in (5, 15, 25)
    ]
    watch.automations.unwritten.extend([*calm, run])
    log = watch.happenings
    log.note(events.UPDATED, "homeassistant", "2026.11.3 to 2026.12.0", at=hue[0].ended - timedelta(seconds=30))
    log.note(events.RELOADED, "automation", "reload", at=hue[1].ended + timedelta(milliseconds=1))
    log.note(events.FAILED, "zha", "setup_retry")
    # The recorder behind while a backup held the database, and backups
    # around it: a line for each group (rules LOOP-14, DASH-19).
    log.note(events.BACKUP_STARTED, at=hue[2].ended - timedelta(seconds=20))
    log.note(events.RECORDER_BEHIND, "backup", "6617|70250|8400", at=hue[2].ended - timedelta(seconds=10))
    # An integration's updates failing, then working again (rule LOOP-15).
    log.note(updates.FAILING, "zha", "switch.porch_light|failed", at=hue[2].ended - timedelta(seconds=8))
    log.note(updates.WORKING, "zha", "switch.porch_light|144|85800000", at=hue[2].ended - timedelta(seconds=6))
    log.note(events.BACKUP_FINISHED, at=hue[2].ended - timedelta(seconds=5))
    log.note(
        commands.HELD, "zha",
        "light.porch|device-1|automation.porch_lights|2300|0|100|400|hue|2200|0|0"
        "|entity:light.porch|reading the data it received|state of binary_sensor.porch_motion",
        at=hue[2].ended - timedelta(seconds=4),
    )
    # A bridge Device Sentinel saw go down and come back (rule LOOP-20).
    log.note(device_states.UPSTREAM_DOWN, "Zigbee2MQTT bridge", "bridge|12", at=hue[2].ended - timedelta(seconds=3))
    log.note(device_states.UPSTREAM_RESTORED, "Zigbee2MQTT bridge", "bridge|12|95", at=hue[2].ended - timedelta(seconds=2))
    # A restart with five integrations slow to set up, and an entity sent
    # command after command (rules EVT-03, LOOP-21, DASH-28).
    back = hue[2].ended - timedelta(seconds=30)
    log.note(events.STOPPING, at=back - timedelta(seconds=33.2))
    for domain, took in (("ping", 19.6), ("google_drive", 7.1), ("zha", 6.6), ("hue", 2.5), ("mqtt", 1.1)):
        log.note(events.SLOW_SET_UP, domain, str(took), at=back)
    log.note(events.STARTED, at=back)
    log.note(floods.FLOOD, "zha", "light.porch|device-1|app|60|60|11800|60", at=back + timedelta(seconds=1))
    log.note(floods.FLOOD_OVER, "zha", "light.porch|device-1|app|1000|1108|358000|438", at=back + timedelta(seconds=2))
    # A device slow to answer, one that never did, and a slow update
    # (rules LOOP-17, LOOP-15).
    log.note(responses.RESPONSE, "zha", "light.porch|device-1|person|confirmed|300|2100|400|||0||light.turn_on|0",
             at=back + timedelta(seconds=3))
    log.note(responses.RESPONSE, "zha", "light.porch|device-1|app|no_response|0|||60000||0||light.turn_off|0",
             at=back + timedelta(seconds=4))
    log.note(updates.SLOW, "zha", "switch.porch_light|43601|30000|5690", at=back + timedelta(seconds=5))
    _answers(hass, watch)
    watch.processor_seconds_per_hour = 5.6
    watch.budget.measured_per_hour = 5.6
    watch.budget.measured_seconds = 900


def _answers(hass: HomeAssistant, watch) -> None:
    """Device Sentinel's answers for two devices: the porch light, set up
    as a device, and a plug known only by its entity (rule DASH-20)."""
    zha = MockConfigEntry(domain="zha", title="Zigbee")
    zha.add_to_hass(hass)
    porch = dr.async_get(hass).async_get_or_create(
        config_entry_id=zha.entry_id, identifiers={("zha", "porch")}, name="Porch light"
    )
    hass.states.async_set("switch.kitchen_plug", "on", {"friendly_name": "Kitchen plug"})
    now = dt_util.utcnow()

    def answer(minutes, entity, device, integration, outcome, who, home, device_ms, usual, held=None, held_by="",
               home_held=0, answer_held=0, late=False, waited=None):
        sent = now - timedelta(minutes=minutes)
        return Answer(
            dt_util.as_local(sent).date().isoformat(), sent.isoformat(), entity, device, integration,
            "light.turn_on", outcome, who, home, device_ms, usual, waited, held, held_by, True, "", late, False,
            home_held, answer_held,
        )

    watch.responses.unwritten.extend([
        # Kept before where a stall held it was known.
        answer(50, "light.porch", porch.id, "zha", "confirmed", "", 40, 300, 310, 210, "hue", None, None),
        answer(40, "light.porch", porch.id, "zha", "confirmed", "Porch lights", 35, 290, 310),
        answer(30, "light.porch", porch.id, "zha", "confirmed", "Porch lights", 160, 520, 310, 320, "hue", 120, 200),
        answer(20, "light.porch", porch.id, "zha", "confirmed", "person", 30, 8200, 310, late=True),
        answer(15, "light.porch", porch.id, "zha", "no_response", "Porch lights", 30, None, 310, waited=10000),
        answer(10, "light.porch", porch.id, "zha", "failed", "person", 25, None, 310),
        answer(5, "switch.kitchen_plug", "", "mqtt", "confirmed", "person", 20, 90, 100),
        answer(4, "switch.kitchen_plug", "", "mqtt", "confirmed", "person", 22, 110, 100),
    ])
    # Every command Latency Sentinel kept (rule LOOP-19): two the porch
    # light answered, one it did not time, and an attic fan Device
    # Sentinel does not watch, one of its commands failed.
    esphome = MockConfigEntry(domain="esphome", title="ESPHome")
    esphome.add_to_hass(hass)
    fan = dr.async_get(hass).async_get_or_create(
        config_entry_id=esphome.entry_id, identifiers={("esphome", "attic")}, name="Attic fan"
    )
    hass.states.async_set("automation.porch_lights", "on", {"friendly_name": "Porch lights"})

    def command(minutes, entity, device, integration, service, who, failed=False, held=0):
        sent = now - timedelta(minutes=minutes)
        return KeptCommand(
            dt_util.as_local(sent).date().isoformat(), sent.isoformat(), entity, device, integration, service, who,
            50 + held, 10 if held else 5, 30 if held else 25, held, "hue" if held else "", failed,
        )

    watch.commands.unwritten.extend([
        command(40, "light.porch", porch.id, "zha", "light.turn_on", "automation.porch_lights"),
        command(30, "light.porch", porch.id, "zha", "light.turn_on", "automation.porch_lights", held=120),
        command(3, "light.porch", porch.id, "zha", "light.turn_off", "person"),
        command(8, "fan.attic", fan.id, "esphome", "fan.turn_on", "person"),
        command(2, "fan.attic", fan.id, "esphome", "fan.set_percentage", "person", failed=True),
    ])
    # Device Sentinel says the attic fan stopped reporting, and the failed
    # command was sent while it had (rule LOOP-20).
    watch.commands.unwritten[-1].device_state = "frozen"
    # The step of the run that sent the held command (rule LOOP-19).
    watch.commands.unwritten[-4].step = "action/1 light.turn_on"
    watch.device_states._read(device_states.EVENT_FAULT, {
        "device_id": fan.id, "name": "Attic fan", "kinds": ["frozen"],
        "since": (now - timedelta(minutes=9)).isoformat(),
    })
    today = dt_util.now().date().isoformat()
    watch.responses.today_date = today
    watch.responses.today = {
        "zha": ResponseDay(today, "zha", 6, 6, 4, 1, 1, 0, 1, 0, 1, 0, 0, [300, 290, 520, 8200]),
        "mqtt": ResponseDay(today, "mqtt", 2, 2, 2, 0, 0, 0, 0, 0, 0, 0, 0, [90, 110]),
    }


async def _ready(hass: HomeAssistant) -> dict:
    """Device Sentinel set up at a version whose answers the Devices view
    shows."""
    return {"version": "0.31.7", "ready": True, "needed": figures.DEVICE_SENTINEL_FROM, "url": figures.DEVICE_SENTINEL_URL}


async def test_capture(hass: HomeAssistant, loaded_entry, hass_ws_client, monkeypatch):
    await hass.config.async_set_time_zone("America/Guayaquil")
    watch = loaded_entry.runtime_data
    # Hue set up on the house and the porch automation known to the
    # registry, so their names open their pages (rule DASH-15).
    MockConfigEntry(domain="hue", title="Hue bridge").add_to_hass(hass)
    er.async_get(hass).async_get_or_create("automation", "automation", "porch_1", suggested_object_id="porch_lights")
    payloads = {"empty": await _replies(hass, hass_ws_client)}
    _fill(hass, watch)
    monkeypatch.setattr(figures, "async_device_sentinel", _ready)
    await _earlier_days(watch.database)
    # Two voice assistants to choose from (rule NOTE-02).
    # A speaker that takes announcements is listed; a television that only
    # plays media is not (rule NOTE-02).
    hass.states.async_set("media_player.kitchen_speaker", "idle",
                          {"friendly_name": "Kitchen speaker", "supported_features": 1 << 20})
    hass.states.async_set("media_player.lounge_tv", "idle", {"friendly_name": "Lounge TV", "supported_features": 1 << 9})
    hass.states.async_set("assist_satellite.hall_voice", "idle", {"friendly_name": "Hall voice"})
    # Two engines a speaker can speak with (rule NOTE-06).
    hass.states.async_set("tts.piper", "unknown", {"friendly_name": "Piper"})
    hass.states.async_set("tts.cloud_say", "unknown", {"friendly_name": "Cloud speech"})
    payloads["full"] = await _replies(hass, hass_ws_client, PERIODS, days=True)
    watch.automations.set_mode(AUTOMATIONS_PAUSED)
    payloads["paused"] = await _replies(hass, hass_ws_client)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.latency_sentinel_monitoring"}, blocking=True
    )
    payloads["off"] = await _replies(hass, hass_ws_client)
    await _busy_days(watch.database)
    payloads["busy"] = await _replies(hass, hass_ws_client, ("last_7_days",))
    # One row a line keeps the file readable and its changes small.
    OUT.write_text(json.dumps(payloads, separators=(",", ":")).replace('],[', '],\n[') + "\n")
