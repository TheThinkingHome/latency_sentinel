# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_lines.py, Version: 0.1.5 (2026-12-27)

"""A coloured line that took time has its length and opens in full; one
that tells of a moment has neither (rule DASH-28)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.latency_sentinel import commands, device_states, events, floods, responses, updates
from custom_components.latency_sentinel.cause import SEEN_BY_WORKERS, Cause, workers_busy
from custom_components.latency_sentinel.events import Happening
from custom_components.latency_sentinel.figures import _events_in_words
from custom_components.latency_sentinel.lines import lengths

AT = dt_util.parse_datetime("2026-12-27T15:29:31+00:00")
HUE = Cause("hue", "aiohue", ("hue/light.py:10 update",), 3)
HELD = "light.porch|device-1|automation.porch|4647|3190|1|300|hue|1455|0|0|||"


def _one(kind: str, detail: str = "", subject: str = "zha") -> float | None:
    happening = Happening(AT, kind, subject, detail)
    return lengths([happening]).get(id(happening))


@pytest.mark.parametrize(("kind", "detail", "seconds"), [
    (events.RECORDER_BEHIND, "5321|6214|3228|preparing", 6.214),
    (events.RECORDER_BEHIND, "5321|6214|3228", 6.214),
    (commands.HELD, HELD, 4.647),
    (responses.RESPONSE, "light.porch|d|person|confirmed|300|2100|400|||0||light.turn_on|0", 2.4),
    (responses.RESPONSE, "light.porch|d|person|no_response|0|||60000||0||light.turn_on|0", 60.0),
    (responses.RESPONSE, "light.porch|d|person|failed|10|||||0||light.turn_on|0", None),
    (updates.WORKING, "|271|3522642", 3522.642),
    (updates.SLOW, "|43601|30000|5690", 43.601),
    (updates.USUAL_PACE, "|1|43601", 43.601),
    (device_states.UPSTREAM_RESTORED, "bridge|78|180", 180.0),
    (device_states.UPSTREAM_RESTORED, "bridge|78", None),
    (floods.FLOOD, "light.porch|d|app|60|60|11800|60", 11.8),
    (floods.FLOOD_OVER, "light.porch|d|app|1000|1108|358000|438", 358.0),
    # One moment each, or nothing readable.
    (events.LOADED, "", None), (events.UNLOADED, "", None), (events.FAILED, "setup_retry", None),
    (events.UPDATED, "0.1.3 to 0.1.4", None), (events.RESTART_ASKED, "restart", None), (events.STOPPING, "", None),
    (events.BACKUP_STARTED, "", None), (updates.FAILING, "|failed", None),
    (device_states.UPSTREAM_DOWN, "bridge|78", None), (commands.HELD, "nonsense", None),
])
def test_what_took_time_has_a_length_and_a_moment_has_none(kind: str, detail: str, seconds: float | None) -> None:
    assert _one(kind, detail) == (pytest.approx(seconds) if seconds is not None else None)


def test_a_start_and_a_backup_run_from_the_line_that_began_them() -> None:
    """In any order given; one with nothing before it has no length, and
    one beginning is never used twice."""
    def at(seconds: float, kind: str) -> Happening:
        return Happening(AT + timedelta(seconds=seconds), kind, "", "")

    crash = at(-500, events.STARTED)
    stopping, started, again = at(0, events.STOPPING), at(33.2, events.STARTED), at(90, events.STARTED)
    backup, finished = at(10, events.BACKUP_STARTED), at(57.8, events.BACKUP_FINISHED)
    found = lengths([finished, again, started, backup, stopping, crash])
    assert found == {id(started): pytest.approx(33.2), id(finished): pytest.approx(47.8)}


def test_the_list_says_which_lines_open() -> None:
    """A start after a crash has no length but opens for its integrations
    slow to set up; one with none has nothing to open."""
    crash = [Happening(AT, events.STARTED, "", ""), Happening(AT, events.SLOW_SET_UP, "ping", "19.6")]
    (line,) = _events_in_words(crash, {})
    assert line["opens"] is True and "seconds" not in line
    (line,) = _events_in_words(crash[:1], {})
    assert "opens" not in line
    (line,) = _events_in_words([Happening(AT, events.LOADED, "hue", "")], {})
    assert "opens" not in line and "seconds" not in line


async def _line(client, at, kind: str) -> dict:
    await client.send_json_auto_id({"type": "latency_sentinel/line", "at": at.isoformat(), "kind": kind})
    return await client.receive_json()


@pytest.mark.usefixtures("only_told_stalls")
async def test_a_start_in_full(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Every integration slow to set up, slowest first, and the stalls
    inside it, longest first; a wait for the workers is no stall."""
    watch = loaded_entry.runtime_data
    now = dt_util.utcnow()
    for seconds, ago in ((0.51, 1.0), (0.9, 5.0), (0.4, 60.0)):
        watch.record_stall(seconds, HUE)
        watch.today_stalls[-1].ended = now - timedelta(seconds=ago)
    watch.record_stall(0.8, workers_busy([("zha", 40)]), seen_by=SEEN_BY_WORKERS, waiting_peak=12)
    watch.today_stalls[-1].ended = now - timedelta(seconds=2)
    log = watch.happenings
    log.note(events.STOPPING, at=now - timedelta(seconds=33.2))
    for domain, took in (("mqtt", "1.1"), ("ping", "19.6"), ("zha", "6.6"), ("hue", "2.5"), ("met", "soon")):
        log.note(events.SLOW_SET_UP, domain, took, at=now)
    log.note(events.STARTED, at=now)
    client = await hass_ws_client(hass)
    for written in (False, True):
        if written:
            await watch.async_write()
        line = (await _line(client, now, events.STARTED))["result"]
        assert (line["title"], line["seconds"]) == ("Home Assistant Started", 33.2)
        assert dt_util.parse_datetime(line["began"]) == now - timedelta(seconds=33.2)
        assert [seconds for _name, seconds in line["bars"]] == [19.6, 6.6, 2.5, 1.1]
        assert [(s["seconds"], s["cause"]) for s in line["stalls"]] == [(0.9, "Philips Hue"), (0.51, "Philips Hue")]
        assert (line["stalls_total"], line["stalls_seconds"]) == (2, 1.41)


@pytest.mark.parametrize(("kind", "subject", "detail", "facts", "bars"), [
    (events.RECORDER_BEHIND, "", "5321|6214|3228|saving|cover.porch|16900|17400",
     [["Furthest Behind", "5.32 s"], ["Most Writes Waiting", "3,228"], ["The Recorder Was", "Saving to the database"],
      ["What Filled It", "16,900 of 17,400 changes came from cover.porch"]], []),
    (events.RECORDER_BEHIND, "", "5321|6214|3228", [["Furthest Behind", "5.32 s"], ["Most Writes Waiting", "3,228"]], []),
    (commands.HELD, "hue", HELD,
     [["Sent By", "automation.porch"], ["Held by a Stall", "Up to 0.30 s, Philips Hue"]],
     [["Waiting Its Turn", 3.19], ["Philips Hue's Own Code", 0.001], ["Waiting for Philips Hue", 1.455]]),
    (responses.RESPONSE, "hue", "light.porch|d|person|confirmed|300|2100|400|||0||light.turn_on|0",
     [["Sent By", "A person"], ["Action", "light.turn_on"], ["The Device's Usual Time", "0.40 s"]],
     [["Home Assistant", 0.3], ["The Device", 2.1]]),
    (responses.RESPONSE, "hue", "light.porch|d||no_response|0|||60000||0||light.turn_on|0",
     [["Sent By", "Not known"], ["Action", "light.turn_on"], ["Result", "The device never answered"]], []),
    (updates.WORKING, "hue", "|271|3522642", [["Updates That Failed", "271"]], []),
    (updates.SLOW, "hue", "|43601|30000|5690", [["Usual Time", "5.69 s"], ["Updates Every", "30.0 s"]], []),
    (updates.USUAL_PACE, "hue", "|2|43601", [["Slow Updates", "2"]], []),
    (device_states.UPSTREAM_RESTORED, "Bridge", "bridge|78|180", [["Devices Cut Off", "78"]], []),
    (floods.FLOOD_OVER, "hue", "light.porch|d|app|1000|1108|358000|438",
     [["Commands", "1,108"], ["Most in a Minute", "438"], ["Sent Most", "an app, 1,000 of them"]], []),
])
async def test_each_kind_in_full(
    hass: HomeAssistant, loaded_entry, hass_ws_client, kind: str, subject: str, detail: str, facts: list, bars: list
) -> None:
    """What each kind keeps, with a label for each; the longest of several
    updates says nothing of when it was."""
    now = dt_util.utcnow()
    loaded_entry.runtime_data.happenings.note(kind, subject, detail, at=now)
    line = (await _line(await hass_ws_client(hass), now, kind))["result"]
    assert (line["facts"], line["bars"]) == (facts, bars)
    assert line["seconds"] == pytest.approx(_one(kind, detail)) and line["words"]
    assert (line["began"] is None) == (kind == updates.USUAL_PACE)


async def test_one_that_lasted_more_than_a_day_counts_all_its_stalls(
    hass: HomeAssistant, loaded_entry, hass_ws_client
) -> None:
    watch = loaded_entry.runtime_data
    now = dt_util.utcnow()
    watch.record_stall(0.7, HUE)
    watch.today_stalls[-1].ended = now - timedelta(hours=40)
    watch.happenings.note(updates.WORKING, "hue", f"|900|{48 * 3600 * 1000}", at=now)
    line = (await _line(await hass_ws_client(hass), now, updates.WORKING))["result"]
    assert line["seconds"] == 48 * 3600 and line["stalls_total"] >= 1


async def test_a_moment_or_a_line_no_longer_kept_is_said(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    now = dt_util.utcnow()
    loaded_entry.runtime_data.happenings.note(events.LOADED, "hue", at=now)
    client = await hass_ws_client(hass)
    for at, kind in ((now, events.LOADED), (now, events.STARTED), (now, "nonsense"), (AT, events.BACKUP_FINISHED)):
        assert (await _line(client, at, kind))["error"]["code"] == "not_found"
