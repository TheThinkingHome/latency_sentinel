# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_responses.py, Version: 0.1.0 (2026-12-24)

"""Device Sentinel's measure of a device's answer: each event paired with
the command it is about, Home Assistant's part taken out, the rest told
when the device was slow, silent or refused (rule LOOP-17)."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.helpers import service as service_helper
from homeassistant.util import dt as dt_util

from custom_components.latency_sentinel import responses
from custom_components.latency_sentinel.automations import _Waiting
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics
from custom_components.latency_sentinel.figures import _response_words
from custom_components.latency_sentinel.loop_watch import SEEN_BY_WORKERS, Stall

from .test_commands import HUE, _Device

# These tests say which stalls there were; the machine adds none of its own.
pytestmark = pytest.mark.usefixtures("only_told_stalls")


@pytest.fixture
def device(hass: HomeAssistant) -> _Device:
    entity = _Device(hass, "light.hall")
    entities = {entity.entity_id: entity}

    async def turn_on(call: ServiceCall) -> None:
        await service_helper.entity_service_call(hass, entities, "async_turn_on", call)

    hass.services.async_register("test", "turn_on", turn_on)
    return entity


async def _command(hass: HomeAssistant, entity, context: Context):
    """Send a command; the moment it was sent, as Device Sentinel reads it."""
    sent = dt_util.now()
    await hass.services.async_call("test", "turn_on", {"entity_id": entity.entity_id}, blocking=True, context=context)
    return sent


def _event(hass: HomeAssistant, context: Context, sent, **fields) -> None:
    data = {
        "context_id": context.id, "device_id": "abc", "entity_id": "light.hall", "integration": "mqtt",
        "service": "light.turn_on", "sent": sent.isoformat(), "set_message": None, "reported": None,
        "gave_up": None, "outcome": "confirmed", "usual_ms": 420, "upstream_down": None, "clock_stepped": False,
    }
    data.update({key: value.isoformat() if hasattr(value, "isoformat") else value for key, value in fields.items()})
    hass.bus.async_fire(responses.EVENT_RESPONSE, data)


@pytest.fixture(autouse=True)
def _quick_settle(monkeypatch) -> None:
    monkeypatch.setattr(responses, "SETTLED_SECONDS", 0.05)


async def _settle(hass: HomeAssistant) -> None:
    """Let each answer heard be read, as it is a second after it is heard."""
    await hass.async_block_till_done()
    await asyncio.sleep(0.15)
    await hass.async_block_till_done()


def _told(loaded_entry) -> list[list[str]]:
    return [h.detail.split("|") for h in loaded_entry.runtime_data.happenings.unwritten if h.kind == responses.RESPONSE]


def _day(loaded_entry) -> responses.ResponseDay:
    return loaded_entry.runtime_data.responses.today["mqtt"]


async def test_heard_only_while_monitoring(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    assert watch.responses.listening
    watch.stop()
    assert not watch.responses.listening and watch.responses.kept == 0
    watch.start()
    assert watch.responses.listening


async def test_a_slow_device_is_told_with_home_assistants_part_taken_out(
    hass: HomeAssistant, loaded_entry, device
) -> None:
    watch = loaded_entry.runtime_data
    context = Context()
    watch.automations._waiting["hall"] = _Waiting(
        "automation", "hall", None, context.id, "automation.hall_lights", "Hall lights",
        dt_util.utcnow() - timedelta(seconds=1), 0.0,
    )
    device.work = 0.3
    sent = await _command(hass, device, context)
    _event(hass, context, sent, reported=sent + timedelta(seconds=2.0))
    await _settle(hass)
    told = _told(loaded_entry)
    assert len(told) == 1, told
    entity, _, who, outcome, home, at_device, usual, *_ = told[0]
    assert (entity, who, outcome, usual) == ("light.hall", "automation.hall_lights", "confirmed", "420")
    assert 300 <= int(home) < 450, told
    # The 2.0 s Device Sentinel measured, less Home Assistant's 0.3 s.
    assert 1550 <= int(at_device) <= 1700, told
    day = _day(loaded_entry)
    assert (day.events, day.paired, day.confirmed, day.told) == (1, 1, 1, 1)


async def test_zigbee2mqtt_is_timed_from_its_set_message(hass: HomeAssistant, loaded_entry, device) -> None:
    context = Context()
    device.work = 0.3
    sent = await _command(hass, device, context)
    _event(hass, context, sent, set_message=sent + timedelta(seconds=0.4), reported=sent + timedelta(seconds=1.9))
    await _settle(hass)
    told = _told(loaded_entry)
    assert len(told) == 1 and told[0][5] == "1500" and told[0][9] == "1", told


async def test_a_quick_answer_is_counted_not_told(hass: HomeAssistant, loaded_entry, device) -> None:
    context = Context()
    sent = await _command(hass, device, context)
    _event(hass, context, sent, reported=sent + timedelta(seconds=0.4))
    await _settle(hass)
    assert _told(loaded_entry) == []
    day = _day(loaded_entry)
    assert (day.paired, day.told) == (1, 0) and 350 <= day.device_ms[0] <= 420, day


async def test_no_answer_and_a_refusal_are_told(hass: HomeAssistant, loaded_entry, device) -> None:
    first, second = Context(), Context()
    sent = await _command(hass, device, first)
    _event(hass, first, sent, outcome="no_response", gave_up=sent + timedelta(seconds=60))
    sent_again = await _command(hass, device, second)
    _event(hass, second, sent_again, outcome="failed", reported=sent_again + timedelta(seconds=0.2))
    await _settle(hass)
    told = _told(loaded_entry)
    assert [t[3] for t in told] == ["no_response", "failed"], told
    assert told[0][7] == "60000"
    day = _day(loaded_entry)
    assert (day.no_response, day.failed, day.told) == (1, 1, 2)


async def test_one_run_two_commands_to_one_entity_are_told_apart(hass: HomeAssistant, loaded_entry, device) -> None:
    """One automation run sends every command under one context: the time
    sent tells two to the same entity apart."""
    context = Context()
    first = await _command(hass, device, context)
    await asyncio.sleep(1.2)
    device.work = 0.3
    second = await _command(hass, device, context)
    _event(hass, context, second, reported=second + timedelta(seconds=1.5))
    await _settle(hass)
    told = _told(loaded_entry)
    # Paired with the second command, whose 0.3 s is taken out.
    assert len(told) == 1 and 300 <= int(told[0][4]) < 450, (told, first)


async def test_an_event_with_no_command_is_counted_and_passed_over(hass: HomeAssistant, loaded_entry) -> None:
    _event(hass, Context(), dt_util.now(), reported=dt_util.now() + timedelta(seconds=3))
    hass.bus.async_fire(responses.EVENT_RESPONSE, {"entity_id": 5})
    await _settle(hass)
    watch = loaded_entry.runtime_data.responses
    assert _told(loaded_entry) == []
    assert (watch.unpaired, watch.unreadable, _day(loaded_entry).paired) == (1, 1, 0)


async def test_a_stall_while_it_waited_marks_the_reading(hass: HomeAssistant, loaded_entry, device) -> None:
    context = Context()
    sent = await _command(hass, device, context)
    loaded_entry.runtime_data.record_stall(0.4, HUE)
    _event(hass, context, sent, reported=dt_util.now() + timedelta(seconds=1.2))
    await _settle(hass)
    told = _told(loaded_entry)
    assert len(told) == 1 and told[0][8] == "hue", told
    assert _day(loaded_entry).touched_by_stall == 1


async def test_commands_are_kept_five_and_a_half_minutes_and_no_more_than_the_ceiling(
    hass: HomeAssistant, loaded_entry, monkeypatch
) -> None:
    from custom_components.latency_sentinel.commands import Sent

    watch = loaded_entry.runtime_data.responses
    now = dt_util.utcnow()

    def sent(seconds_ago: float) -> Sent:
        at = now - timedelta(seconds=seconds_ago)
        return Sent("light.hall", "c", at, at, 0.0, 0.0, lambda: "")

    watch.note(sent(400))
    watch.note(sent(0))
    assert watch.kept == 1
    monkeypatch.setattr(responses, "KEPT_AT_MOST", 3)
    for _ in range(5):
        watch.note(sent(0))
    assert watch.kept == 3 and watch.dropped == 3


async def test_the_answers_are_in_the_diagnostics(hass: HomeAssistant, loaded_entry, device) -> None:
    context = Context()
    sent = await _command(hass, device, context)
    _event(hass, context, sent, reported=sent + timedelta(seconds=0.6))
    await _settle(hass)
    found = (await async_get_config_entry_diagnostics(hass, loaded_entry))["responses_today"]
    assert found["listening"] is True
    assert found["integrations"]["mqtt"]["paired"] == 1
    assert 550 <= found["integrations"]["mqtt"]["device_ms_typical"] <= 620, found


def test_the_words() -> None:
    assert _response_words("light.hall|abc|automation.hall_lights|confirmed|100|1800|420||||") == (
        "Command to light.hall from automation.hall_lights: 0.10 s in Home Assistant, "
        "1.80 s for the device to answer (usually 0.42 s) (Device Sentinel)"
    )
    assert _response_words("lock.front|abc||no_response|20|||300000|hue|0|zigbee_bridge", {"hue": "Philips Hue"}) == (
        "Command to lock.front: 0.02 s in Home Assistant, no answer from the device after 5 min, while zigbee_bridge "
        "was down; Home Assistant was held by Philips Hue meanwhile, so it may read late (Device Sentinel)"
    )
    assert _response_words("light.hall|abc|person|failed|10|200||||0|") == (
        "Command to light.hall from a person: 0.01 s in Home Assistant, the device reported it failed (Device Sentinel)"
    )


async def test_a_line_is_kept_in_utc_whatever_offset_device_sentinel_sends(
    hass: HomeAssistant, loaded_entry, device
) -> None:
    """A live finding: Device Sentinel sends the house's local time, and the
    line was kept with that offset while every other line is in UTC."""
    context = Context()
    sent = await _command(hass, device, context)
    local = dt_util.get_default_time_zone()
    _event(hass, context, sent.astimezone(local), reported=(sent + timedelta(seconds=1.5)).astimezone(local))
    await _settle(hass)
    line = [h for h in loaded_entry.runtime_data.happenings.unwritten if h.kind == responses.RESPONSE][0]
    assert line.at.utcoffset() == timedelta(0), line.at


async def test_an_answer_after_five_seconds_may_be_a_press_on_the_switch(
    hass: HomeAssistant, loaded_entry, device
) -> None:
    """A live finding: switch.bath_master_shower_lights was seen on 29.5 s
    after the command; past 5 s the answer cannot carry the command's
    context, so it may have been someone at the switch. Still counted."""
    context = Context()
    sent = await _command(hass, device, context)
    _event(hass, context, sent, set_message=sent, reported=sent + timedelta(seconds=29.5))
    await _settle(hass)
    told = _told(loaded_entry)
    assert len(told) == 1 and told[0][11] == "light.turn_on" and told[0][12] == "1", told
    assert _response_words("|".join(told[0])).endswith(
        "seen on after 29.5 s (usually 0.42 s); may include a press on the switch (Device Sentinel)"
    )
    assert _day(loaded_entry).device_ms == [29500]


def test_a_devices_answer_is_a_commands_line() -> None:
    from custom_components.latency_sentinel.figures import _event_words, group_of

    assert group_of(responses.RESPONSE, "mqtt") == "commands"
    assert _event_words(responses.RESPONSE, "MQTT", "light.hall|abc||confirmed|100|1800|||||").startswith(
        "Command to light.hall: 0.10 s in Home Assistant, 1.80 s for the device to answer"
    )


async def test_the_sender_is_the_run_that_had_started_not_one_started_straight_after(
    hass: HomeAssistant, loaded_entry, device
) -> None:
    watch = loaded_entry.runtime_data
    context = Context()
    watch.automations._waiting["light"] = _Waiting(
        "script", "light", None, context.id, "script.light_the_room", "Light the room",
        dt_util.utcnow() - timedelta(seconds=1), 0.0,
    )
    sent = await _command(hass, device, context)
    # The script turns on another straight after the command, as one does
    # when it holds Home Assistant at once.
    watch.automations._waiting["hold"] = _Waiting(
        "script", "hold", None, context.id, "script.hold", "Hold",
        watch.responses._kept[-1].sent + timedelta(seconds=0.01), 0.0,
    )
    _event(hass, context, sent, reported=sent + timedelta(seconds=2.0))
    await _settle(hass)
    told = _told(loaded_entry)
    assert len(told) == 1 and told[0][2] == "script.light_the_room", told


async def test_a_run_started_just_after_is_still_the_sender_when_no_other_had_started(
    hass: HomeAssistant, loaded_entry, device
) -> None:
    watch = loaded_entry.runtime_data
    context = Context()
    sent = await _command(hass, device, context)
    watch.automations._waiting["light"] = _Waiting(
        "script", "light", None, context.id, "script.light_the_room", "Light the room",
        watch.responses._kept[-1].sent + timedelta(seconds=0.01), 0.0,
    )
    _event(hass, context, sent, reported=sent + timedelta(seconds=2.0))
    await _settle(hass)
    told = _told(loaded_entry)
    assert len(told) == 1 and told[0][2] == "script.light_the_room", told


async def test_an_answer_heard_as_a_stall_ends_is_read_once_the_stall_is_recorded(
    hass: HomeAssistant, loaded_entry, device
) -> None:
    context = Context()
    sent = await _command(hass, device, context)
    await asyncio.sleep(1.65)
    # The switch answered at once, but Home Assistant was held: the answer
    # is heard the moment the hold ends, before the hold is recorded.
    _event(hass, context, sent, set_message=sent + timedelta(seconds=0.02), reported=dt_util.now())
    await hass.async_block_till_done()
    loaded_entry.runtime_data.record_stall(1.6, HUE)
    await _settle(hass)
    day = _day(loaded_entry)
    assert day.touched_by_stall == 1, day
    # The hold was Home Assistant's time, not the switch's: no line.
    assert _told(loaded_entry) == [] and day.device_ms[0] < 300, day


async def test_a_stall_while_the_answer_waited_is_not_the_devices_time(
    hass: HomeAssistant, loaded_entry, device
) -> None:
    context = Context()
    sent = await _command(hass, device, context)
    await asyncio.sleep(1.65)
    loaded_entry.runtime_data.record_stall(1.6, HUE)
    _event(hass, context, sent, set_message=sent + timedelta(seconds=0.02), reported=dt_util.now())
    await _settle(hass)
    day = _day(loaded_entry)
    assert day.touched_by_stall == 1 and _told(loaded_entry) == [] and day.device_ms[0] < 300, day
    # Kept apart from Home Assistant's own part, so the Devices view draws
    # the hold as its own part of the bar (rule DASH-20).
    (answer,) = loaded_entry.runtime_data.responses.unwritten
    print(f"held while the answer waited: {answer.answer_held_ms} ms; in Home Assistant's part: {answer.home_held_ms} ms")
    assert answer.home_held_ms == 0
    assert 1500 <= answer.answer_held_ms <= 1650


async def test_only_the_stalls_since_the_command_are_read(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    now = dt_util.utcnow()
    watch.today_stalls[:] = [
        Stall(now - timedelta(seconds=600), 0.4, False, HUE),
        Stall(now - timedelta(seconds=3), 0.4, False, HUE, SEEN_BY_WORKERS),
        Stall(now - timedelta(seconds=2), 0.5, False, HUE),
        Stall(now - timedelta(seconds=1), 0.6, False, HUE),
    ]
    # Newest first, waits for the workers left out, and nothing from
    # before the moment asked for, however many the day holds.
    assert [stall.seconds for stall in watch.stalls_since(now - timedelta(seconds=10))] == [0.6, 0.5]


@pytest.mark.parametrize("outcome", ["no_response", "failed"])
async def test_an_answer_that_never_came_is_not_marked_by_a_stall(
    hass: HomeAssistant, loaded_entry, device, outcome
) -> None:
    context = Context()
    sent = await _command(hass, device, context)
    await asyncio.sleep(0.3)
    loaded_entry.runtime_data.record_stall(0.2, HUE)
    _event(hass, context, sent, outcome=outcome, gave_up=dt_util.now())
    await _settle(hass)
    day = _day(loaded_entry)
    told = _told(loaded_entry)
    # Told, but not marked: a stall during the wait does not explain it.
    assert day.touched_by_stall == 0 and len(told) == 1 and told[0][8] == "", (day, told)


def _file_rows(hass: HomeAssistant, query: str) -> list[tuple]:
    import sqlite3  # noqa: PLC0415

    from custom_components.latency_sentinel.database import FILE, FOLDER  # noqa: PLC0415

    with sqlite3.connect(hass.config.path(FOLDER, FILE)) as connection:
        return connection.execute(query).fetchall()


async def test_each_answer_is_kept_in_the_file(hass: HomeAssistant, loaded_entry, device) -> None:
    """Every paired answer is kept for study, told or not (rules LOOP-17,
    STOR-06): who sent it, Home Assistant's part, the device's time and
    any stall's hold, in milliseconds."""
    context = Context()
    sent = await _command(hass, device, context)
    _event(hass, context, sent, set_message=sent + timedelta(seconds=0.01), reported=sent + timedelta(seconds=0.21))
    await _settle(hass)
    watch = loaded_entry.runtime_data
    assert len(watch.responses.unwritten) == 1
    await watch.async_write()
    assert watch.responses.unwritten == []
    ((entity, integration, service, outcome, device_ms, held_ms, from_set, told, home_held, answer_held),) = _file_rows(
        hass,
        "SELECT entity_id, integration, service, outcome, device_ms, held_ms, from_set_message, told,"
        " home_held_ms, answer_held_ms FROM answers",
    )
    assert (entity, integration, service, outcome, from_set, told) == (
        "light.hall", "mqtt", "light.turn_on", "confirmed", 1, 0,
    )
    assert 190 <= device_ms <= 210 and held_ms == 0
    assert (home_held, answer_held) == (0, 0)


async def test_the_days_answer_counts_survive_a_restart(hass: HomeAssistant, loaded_entry, device) -> None:
    """Today's counts are written with the hour's write and read back at
    start, so a restart no longer starts them again (rule STOR-08)."""
    context = Context()
    sent = await _command(hass, device, context)
    _event(hass, context, sent, reported=sent + timedelta(seconds=0.2))
    await _settle(hass)
    watch = loaded_entry.runtime_data
    await watch.async_write()
    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    watch = loaded_entry.runtime_data
    day = watch.responses.today["mqtt"]
    assert (day.events, day.paired, day.confirmed, len(day.device_ms)) == (1, 1, 1, 1), day
    context = Context()
    sent = await _command(hass, device, context)
    _event(hass, context, sent, reported=sent + timedelta(seconds=0.2))
    await _settle(hass)
    assert (day.events, day.paired, len(day.device_ms)) == (2, 2, 2), day


async def test_yesterdays_answer_counts_are_written_at_midnight(hass: HomeAssistant, loaded_entry) -> None:
    from custom_components.latency_sentinel.responses import ResponseDay  # noqa: PLC0415

    watch = loaded_entry.runtime_data
    yesterday = (dt_util.now().date() - timedelta(days=1)).isoformat()
    watch.responses.today_date = yesterday
    watch.responses.today = {"mqtt": ResponseDay(yesterday, "mqtt", events=5, paired=5, confirmed=5, device_ms=[120])}
    watch.responses.new_day()
    assert watch.responses.today == {} and len(watch.responses.finished) == 1
    await watch.async_write()
    assert watch.responses.finished == []
    (day,) = await watch.database.async_load_answer_days(dt_util.now().date() - timedelta(days=1))
    assert (day.integration, day.events, day.device_ms) == ("mqtt", 5, [120])


async def test_a_stalls_hold_on_an_answer_is_counted_by_length(hass: HomeAssistant, loaded_entry, device) -> None:
    context = Context()
    sent = await _command(hass, device, context)
    await asyncio.sleep(0.7)
    loaded_entry.runtime_data.record_stall(0.65, HUE)
    _event(hass, context, sent, set_message=sent + timedelta(seconds=0.02), reported=dt_util.now())
    await _settle(hass)
    day = _day(loaded_entry)
    assert (day.touched_under_half_second, day.touched_half_to_one_second, day.touched_one_second_or_more) == (0, 1, 0)
    answer = loaded_entry.runtime_data.responses.unwritten[-1]
    assert answer.held_by == "hue" and 500 <= answer.held_ms < 1000, answer


async def test_answers_waiting_for_a_write_are_let_go_past_the_most(
    hass: HomeAssistant, loaded_entry, device, monkeypatch
) -> None:
    monkeypatch.setattr(responses, "UNWRITTEN_AT_MOST", 1)
    for _ in range(2):
        context = Context()
        sent = await _command(hass, device, context)
        _event(hass, context, sent, reported=sent + timedelta(seconds=0.2))
        await _settle(hass)
    watch = loaded_entry.runtime_data.responses
    assert len(watch.unwritten) == 1 and watch.let_go == 1
