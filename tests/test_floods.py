# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_floods.py, Version: 0.1.4 (2026-12-27)

"""One entity sent command after command: told once as it begins and once
when it is over, with how many and who sent most, and never for what a
house sends in normal use (rule LOOP-21)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.latency_sentinel import floods
from custom_components.latency_sentinel.figures import _event_words, _events_in_words, group_of
from custom_components.latency_sentinel.floods import FLOOD, FLOOD_COMMANDS, FLOOD_OVER, FloodWatch

START = dt_util.parse_datetime("2026-12-27T07:43:52+00:00")


@pytest.fixture
def told(hass: HomeAssistant, monkeypatch):
    """A flood watch on a clock the test sets, and what it told."""
    lines: list[tuple] = []
    watch = FloodWatch(hass, lambda *line: lines.append(line))
    watch.lines = lines
    watch.at = lambda seconds: monkeypatch.setattr(
        floods.dt_util, "utcnow", lambda: START + timedelta(seconds=seconds)
    )
    yield watch
    watch.stop()


def _look(watch: FloodWatch) -> None:
    """The look that would come a minute on, made now."""
    watch._unsub()
    watch._check_over()


def _send(watch: FloodWatch, seconds: float, who: str = "app", entity: str = "cover.porch") -> None:
    watch.note(entity, "motion_blinds", "dev1", who, START + timedelta(seconds=seconds))


def test_a_flood_is_told_as_it_begins_and_when_it_is_over(told) -> None:
    """600 commands, five a second for two minutes: a line at the 60th,
    and one when a minute has passed with fewer."""
    for i in range(600):
        _send(told, i * 0.2)
    ((kind, integration, detail, at),) = told.lines
    assert (kind, integration) == (FLOOD, "motion_blinds")
    assert detail == "cover.porch|dev1|app|60|60|11800|60" and at == START + timedelta(seconds=11.8)
    # Still going on at the first look, over at the next.
    told.at(121)
    _look(told)
    assert len(told.lines) == 1 and told._unsub is not None
    told.at(181)
    _look(told)
    kind, integration, detail, at = told.lines[1]
    assert (kind, integration) == (FLOOD_OVER, "motion_blinds")
    assert detail == "cover.porch|dev1|app|600|600|119800|301" and at == START + timedelta(seconds=119.8)
    assert told._floods == {} and told._lately == {} and told._unsub is None


def test_what_a_house_sends_is_never_a_flood(told) -> None:
    """59 within a minute, and one a second or slower for an hour."""
    for i in range(FLOOD_COMMANDS - 1):
        _send(told, i * 0.1)
    for i in range(3000):
        _send(told, 100 + i * 1.1, entity="light.porch")
    assert told.lines == [] and told._unsub is None


def test_each_entity_is_counted_by_itself(told) -> None:
    """A scene of 200 lights is no flood."""
    for i in range(200):
        _send(told, 0.0, entity=f"light.lamp_{i}")
    assert told.lines == []


def test_a_few_after_the_flood_are_not_part_of_it(told) -> None:
    """A trickle after it: the flood ends at its last command that still
    had 60 in the minute before it."""
    for i in range(100):
        _send(told, i * 0.1)
    for i in range(5):
        _send(told, 80 + i * 10)
    told.at(130)
    _look(told)
    assert told.lines[1][2] == "cover.porch|dev1|app|100|100|9900|100"


def test_the_one_that_sent_most_is_named(told) -> None:
    for i in range(90):
        _send(told, i * 0.1, who="automation.porch" if i % 3 else "person")
    told.at(200)
    _look(told)
    assert told.lines[0][2].split("|")[2:5] == ["automation.porch", "40", "60"]
    assert told.lines[1][2].split("|")[2:5] == ["automation.porch", "60", "90"]


def test_the_lines_are_told_in_plain_words() -> None:
    assert _event_words(FLOOD, "Motion Blinds", "cover.porch|dev1|app|60|60|11800|60") == (
        "Command to cover.porch sent again and again: 60 in 11.8 s, all from an app"
    )
    assert _event_words(FLOOD_OVER, "Motion Blinds", "cover.porch|dev1|app|1000|1108|358000|438") == (
        "Command to cover.porch no longer sent again and again: 1,108 in 5 min 58 s, up to 438 in a minute,"
        " most of them from an app"
    )
    assert _event_words(FLOOD, "Motion Blinds", "cover.porch|dev1||60|60|11800|60").endswith("60 in 11.8 s")
    assert _event_words(FLOOD, "Motion Blinds", "nonsense") == "Too many commands to Motion Blinds"
    assert group_of(FLOOD, "motion_blinds") == group_of(FLOOD_OVER, "motion_blinds") == "problems"


def test_a_floods_line_opens_its_device_and_its_automation() -> None:
    from custom_components.latency_sentinel.events import Happening  # noqa: PLC0415

    detail = "cover.porch|dev1|automation.porch|60|60|11800|60"
    (line,) = _events_in_words([Happening(START, FLOOD, "motion_blinds", detail)], {"motion_blinds": "Motion Blinds"})
    assert line["words"].endswith("all from automation.porch")
    assert line["links"] == [
        {"words": "cover.porch", "view": "devices", "device": "dev1"},
        {"words": "automation.porch", "view": "automations", "find": "automation.porch"},
    ]
