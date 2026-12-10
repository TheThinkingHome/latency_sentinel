# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_recorder_behind.py, Version: 0.0.6 (2026-12-10)

"""The recorder falling behind: how far behind history fell, measured
with markers through the recorder's line at each look, for how long,
the most writes waiting and what held the database; told at 5 s or
more, never counted as a stall; and the recorder stopping told once,
with a card (rule LOOP-14)."""

from __future__ import annotations

import asyncio
from collections import deque

from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import issue_registry as ir

from custom_components.latency_sentinel import events
from custom_components.latency_sentinel.const import DOMAIN, RECORDER_STOPPED_ISSUE
from custom_components.latency_sentinel.figures import _recorder_words, fmt_length
from custom_components.latency_sentinel.watchdog import STOPPED_CHECK_LOOKS, Watchdog
from custom_components.latency_sentinel.recorder_watch import (
    BACKUP,
    MARKERS_AT_MOST,
    RecorderWatch,
    stopped,
)


class _Recorder:
    """A stand-in for the recorder: its line's length, and the markers
    added to it, run when the test says."""

    def __init__(self) -> None:
        self.backlog = 0
        self.tasks: list = []
        self._database_lock_task = None
        self.migration_in_progress = False

    def queue_task(self, task) -> None:
        self.tasks.append(task)

    def is_alive(self) -> bool:
        return True


class _Marker:
    def __init__(self, sent: float, arrived: deque) -> None:
        self.sent = sent
        self.arrived = arrived


def _reach(recorder: _Recorder, waited: float) -> None:
    """The recorder reaches every marker in its line, each having waited
    this long."""
    for task in recorder.tasks:
        task.arrived.append((task.sent, task.sent + waited))
    recorder.tasks.clear()


def test_how_far_behind_is_the_longest_any_marker_waited() -> None:
    recorder = _Recorder()
    watch = RecorderWatch(recorder, _Marker)
    recorder.backlog = 40
    assert watch.look(100.0, held_all=False) is None
    _reach(recorder, 2.0)
    recorder.backlog = 9000
    recorder._database_lock_task = object()
    assert watch.look(100.1, held_all=False) is None
    _reach(recorder, 6.617)
    recorder.backlog = 0
    behind, lasted, peak, cause = watch.look(100.2, held_all=False)
    assert (
        abs(behind - 6.617) < 1e-9
        and abs(lasted - 0.1) < 1e-9
        and peak == 9000
        and cause == BACKUP
    )


def test_under_five_seconds_behind_is_not_told() -> None:
    recorder = _Recorder()
    watch = RecorderWatch(recorder, _Marker)
    recorder.backlog = 40
    watch.look(1.0, held_all=False)
    _reach(recorder, 4.99)
    recorder.backlog = 0
    assert watch.look(1.1, held_all=False) is None
    assert not watch.going


def test_it_waits_for_its_markers_before_ending() -> None:
    """The line empty, but a marker not yet reached: not ended until it
    is, so its wait is counted."""
    recorder = _Recorder()
    watch = RecorderWatch(recorder, _Marker)
    recorder.backlog = 40
    watch.look(1.0, held_all=False)
    recorder.backlog = 0
    assert watch.look(1.1, held_all=False) is None and watch.going
    _reach(recorder, 7.5)
    assert watch.look(1.2, held_all=False)[0] == 7.5


def test_markers_are_added_only_while_writes_wait_and_never_past_the_limit() -> None:
    recorder = _Recorder()
    watch = RecorderWatch(recorder, _Marker)
    for at in range(5):
        watch.look(float(at), held_all=False)
    assert recorder.tasks == []
    recorder.backlog = 5
    for at in range(MARKERS_AT_MOST + 50):
        watch.look(10.0 + at / 10, held_all=False)
    assert len(recorder.tasks) == MARKERS_AT_MOST
    watch.look(500.0, held_all=True)
    assert len(recorder.tasks) == MARKERS_AT_MOST


def test_a_stopped_recorder_is_known() -> None:
    recorder = _Recorder()
    recorder._event_listener = object()
    recorder._queue_watcher = object()
    assert not stopped(recorder)
    recorder._event_listener = recorder._queue_watcher = None
    assert stopped(recorder)
    recorder._event_listener = object()
    recorder.is_alive = lambda: False
    assert stopped(recorder)


def test_it_is_told_in_plain_words_to_the_millisecond() -> None:
    assert (
        fmt_length(6.617) == "6.62 s"
        and fmt_length(42.31) == "42.3 s"
        and fmt_length(70.25) == "1 min 10 s"
    )
    assert _recorder_words("backup", "6617|70250|8400") == (
        "History 6.62 s behind for 1 min 10 s, 8,400 writes waiting, while a backup held the database"
    )
    assert _recorder_words("", "5003|900|1").endswith("1 write waiting")
    assert _recorder_words("", "broken") == "History fell behind"


async def test_a_stopped_recorder_is_seen_once() -> None:
    """Looked for once a second; once seen, never handed on again."""
    loop = asyncio.get_running_loop()
    told: list[bool] = []
    watchdog = Watchdog(loop, lambda *args: None)
    watchdog.on_recorder_stopped = lambda: told.append(True)
    recorder = _Recorder()
    recorder.is_alive = lambda: False
    watch = RecorderWatch(recorder, _Marker)
    for _ in range(STOPPED_CHECK_LOOKS * 5):
        assert watchdog._watch_recorder(watch, held_all=False)
    await asyncio.sleep(0)
    assert told == [True]


async def test_a_stopped_recorder_is_told_with_a_card(
    hass: HomeAssistant, loaded_entry
) -> None:
    watch = loaded_entry.runtime_data
    watch._recorder_stopped()
    told = [h for h in watch.happenings.unwritten if h.kind == events.RECORDER_STOPPED]
    assert len(told) == 1
    assert (
        ir.async_get(hass).async_get_issue(DOMAIN, RECORDER_STOPPED_ISSUE) is not None
    )
    # A new start clears the card: the recorder is recording again.
    watch._find_recorder()
    assert ir.async_get(hass).async_get_issue(DOMAIN, RECORDER_STOPPED_ISSUE) is None


async def test_the_recorder_stopping_as_home_assistant_stops_is_not_told(
    hass: HomeAssistant, loaded_entry
) -> None:
    watch = loaded_entry.runtime_data
    watch.watchdog.recorder_stopped_said = True
    hass.set_state(CoreState.stopping)
    watch._recorder_stopped()
    hass.set_state(CoreState.running)
    assert not [
        h for h in watch.happenings.unwritten if h.kind == events.RECORDER_STOPPED
    ]
    assert ir.async_get(hass).async_get_issue(DOMAIN, RECORDER_STOPPED_ISSUE) is None
    assert watch.watchdog.recorder_stopped_said is False
