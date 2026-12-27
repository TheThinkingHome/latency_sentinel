# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_recorder_behind.py, Version: 0.1.4 (2026-12-27)

"""The recorder falling behind: how far behind history fell, measured
with markers through the recorder's line at each look, for how long,
the most writes waiting and what held the database; told at 5 s or
more, never counted as a stall; and the recorder stopping told once,
with a card (rule LOOP-14)."""

from __future__ import annotations

import asyncio
import threading
import time
from collections import deque
from types import SimpleNamespace

import pytest
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from custom_components.latency_sentinel import events, recorder_watch
from custom_components.latency_sentinel.const import DOMAIN, RECORDER_STOPPED_ISSUE
from custom_components.latency_sentinel.figures import _recorder_words, fmt_length
from custom_components.latency_sentinel.watchdog import STOPPED_CHECK_LOOKS, Watchdog
from custom_components.latency_sentinel.recorder_watch import (
    BACKUP,
    MARKERS_AT_MOST,
    RecorderWatch,
    Writers,
    recorder_step,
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
    behind, lasted, peak, cause, _step = watch.look(100.2, held_all=False)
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
    # The wait is a difference of two clock readings, so it can come out a
    # hair off 7.5 when the clock sits just below a power of two.
    assert watch.look(1.2, held_all=False)[0] == pytest.approx(7.5)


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


def test_the_step_is_told_in_plain_words() -> None:
    assert _recorder_words("", "302806|303005|1432|saving") == (
        "History 5 min 3 s behind for 5 min 3 s, 1,432 writes waiting, while the recorder was saving to the database"
    )
    assert _recorder_words("", "6000|7000|10|statistics").endswith(
        "while the recorder was working out long-term statistics"
    )
    assert _recorder_words("", "6000|7000|10|i:hue", {"hue": "Philips Hue"}).endswith(
        "while the recorder was running work for Philips Hue"
    )
    # A backup is told as before, whatever step was seen; a step not known
    # adds nothing.
    assert _recorder_words("backup", "6000|7000|10|backup").endswith("while a backup held the database")
    assert _recorder_words("", "6000|7000|10|").endswith("10 writes waiting")
    assert _recorder_words("", "6000|7000|10|something_new").endswith("10 writes waiting")


# ------------------------------------------------- what the recorder was doing

# Code compiled as if it lived in the recorder's folder and an
# integration's, so its frames are placed there and its steps are read by
# their names, as Home Assistant's own are.
RECORDER_CODE = """
class Recorder:
    def __init__(self, release):
        self.release = release

    def _commit_event_session_or_retry(self):
        self._commit_event_session()

    def _commit_event_session(self):
        self.release.wait(10)

    def _wait_startup_or_shutdown(self):
        self.release.wait(10)


class StatisticsTask:
    def run(self, instance):
        work_for_an_integration(instance.release)
"""

INTEGRATION_CODE = """
def work_for_an_integration(release):
    release.wait(10)
"""


def _placed(folder: str, code: str, names: dict) -> dict:
    exec(compile(code, f"/usr/src/homeassistant/homeassistant/components/{folder}/core.py", "exec"), names)  # noqa: S102
    return names


def _thread_held_in(target, *args) -> tuple[threading.Thread, threading.Event]:
    thread = threading.Thread(target=target, args=args)
    thread.start()
    time.sleep(0.05)
    return thread


def test_the_step_is_read_from_the_recorders_thread() -> None:
    release = threading.Event()
    recorder = _placed("recorder", RECORDER_CODE, {})
    thread = _thread_held_in(recorder["Recorder"](release)._commit_event_session_or_retry)
    try:
        assert recorder_step(thread) == "saving"
    finally:
        release.set()
        thread.join()


def test_waiting_for_home_assistant_to_start_is_a_step() -> None:
    """The recorder saves nothing until Home Assistant has started: the
    history line after each restart (rule LOOP-14)."""
    release = threading.Event()
    recorder = _placed("recorder", RECORDER_CODE, {})
    thread = _thread_held_in(recorder["Recorder"](release)._wait_startup_or_shutdown)
    try:
        assert recorder_step(thread) == "starting"
    finally:
        release.set()
        thread.join()
    assert _recorder_words("", "18296|18782|3168|starting") == (
        "History 18.3 s behind for 18.8 s, 3,168 writes waiting,"
        " while the recorder was waiting for Home Assistant to finish starting"
    )


def test_the_recorders_own_step_outranks_the_integration_it_calls() -> None:
    release = threading.Event()
    integration = _placed("hue", INTEGRATION_CODE, {})
    recorder = _placed("recorder", RECORDER_CODE, {"work_for_an_integration": integration["work_for_an_integration"]})
    thread = _thread_held_in(recorder["StatisticsTask"]().run, recorder["Recorder"](release))
    try:
        assert recorder_step(thread) == "statistics"
    finally:
        release.set()
        thread.join()


def test_an_integrations_work_is_named_when_no_step_is_known() -> None:
    release = threading.Event()
    integration = _placed("hue", INTEGRATION_CODE, {})
    thread = _thread_held_in(integration["work_for_an_integration"], release)
    try:
        assert recorder_step(thread) == "i:hue"
    finally:
        release.set()
        thread.join()


def test_a_step_of_the_same_name_outside_the_recorder_is_not_read() -> None:
    release = threading.Event()
    elsewhere = _placed("not_the_recorder", RECORDER_CODE.replace("work_for_an_integration(instance.release)", "pass"), {})
    thread = _thread_held_in(elsewhere["Recorder"](release)._commit_event_session_or_retry)
    try:
        assert recorder_step(thread) == "i:not_the_recorder"
    finally:
        release.set()
        thread.join()


def test_a_recorder_that_cannot_be_read_has_no_step() -> None:
    assert recorder_step(object()) == ""


def test_the_step_is_read_at_five_seconds_and_each_time_the_wait_doubles(monkeypatch) -> None:
    reads: list[float] = []
    steps = iter(["saving", "saving", "statistics", "saving", "saving", "saving", "statistics"])

    def read(instance) -> str:
        reads.append(1.0)
        return next(steps)

    monkeypatch.setattr(recorder_watch, "recorder_step", read)
    recorder = _Recorder()
    watch = RecorderWatch(recorder, _Marker)
    recorder.backlog = 50
    watch.look(time.monotonic(), held_all=False)
    first = watch.sent[0]
    # Reads just past 5, 10, 20, 40, 80 and 160 s, and none just before:
    # a clock reading plus a whole number of seconds, less the reading, can
    # come back a hair short, so no look lands on a boundary itself.
    for due in (5, 10, 20, 40, 80, 160):
        before = len(reads)
        watch.look(first + due - 0.01, held_all=False)
        assert len(reads) == before, f"read before {due} s"
        watch.look(first + due + 0.01, held_all=False)
        assert len(reads) == before + 1, f"no read at {due} s"
    assert len(reads) == 6
    # Not while all of Python is held.
    watch.look(first + 400, held_all=True)
    assert len(reads) == 6
    _reach(recorder, 7.0)
    recorder.backlog = 0
    assert watch.look(first + 500, held_all=False)[4] == "saving"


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


# ------------------------------------------- what filled the recorder's line

def _writers(hass: HomeAssistant, counts: dict[str, int], keeps=None, left_out=()) -> Writers:
    writers = Writers(hass, SimpleNamespace(entity_filter=keeps, exclude_event_types=set(left_out)))
    writers.counts.update(counts)
    return writers


def test_what_filled_the_line_is_named_only_when_it_made_most_of_it(hass: HomeAssistant) -> None:
    assert _writers(hass, {"cover.porch": 90, "light.hall": 90}).named() == ("cover.porch", 90, 180)
    assert _writers(hass, {"cover.porch": 89, "light.hall": 88, "light.den": 3}).named() is None
    # Too few to say.
    assert _writers(hass, {"cover.porch": 99}).named() is None
    assert _writers(hass, {"e:busy_remote": 500, "light.hall": 3}).named() == ("e:busy_remote", 500, 503)


def test_what_the_recorder_leaves_out_filled_nothing(hass: HomeAssistant) -> None:
    """An entity or a kind of event the user keeps out of history never
    reached the recorder's line."""
    counts = {"sensor.chatty": 5000, "e:busy_remote": 5000, "cover.porch": 150, "light.hall": 20}
    writers = _writers(hass, counts, lambda entity_id: entity_id != "sensor.chatty", ["busy_remote"])
    assert writers.named() == ("cover.porch", 150, 170)


async def test_an_integration_whose_entities_did_together_is_named(hass: HomeAssistant) -> None:
    registry = er.async_get(hass)
    ids = [registry.async_get_or_create("cover", "motion_blinds", f"b{i}").entity_id for i in range(5)]
    counts = {**dict.fromkeys(ids, 100), "light.hall": 90, "light.den": 90}
    assert _writers(hass, counts).named() == ("i:motion_blinds", 500, 680)


def test_what_fills_the_line_is_counted_from_a_second_behind() -> None:
    """Not before, never for a second Python was held in, and no longer
    once the line is empty."""
    recorder = _Recorder()
    watch = RecorderWatch(recorder, _Marker)
    recorder.backlog = 40
    now = time.monotonic()
    watch.look(now, held_all=False)
    watch.look(now + 0.9, held_all=False)
    assert not watch.counting
    watch.look(now + 1.2, held_all=True)
    assert not watch.counting
    watch.look(now + 1.3, held_all=False)
    assert watch.counting
    _reach(recorder, 1.4)
    recorder.backlog = 0
    watch.look(now + 1.5, held_all=False)
    assert not watch.counting


async def test_a_backup_or_a_start_names_nothing(hass: HomeAssistant, loaded_entry) -> None:
    """Those explain the line by themselves."""
    watch = loaded_entry.runtime_data
    watch.writers = _writers(hass, {"cover.porch": 900})
    watch._recorder_behind(9.0, 9.0, 900, BACKUP, "")
    watch._recorder_behind(9.0, 9.0, 900, "", "starting")
    watch._recorder_behind(9.0, 9.0, 900, "", "saving")
    told = [h.detail for h in watch.happenings.unwritten if h.kind == events.RECORDER_BEHIND]
    assert told == ["9000|9000|900|", "9000|9000|900|starting", "9000|9000|900|saving|cover.porch|900|900"]


def test_what_filled_the_line_is_told_in_plain_words() -> None:
    words = "History 5 min 52 s behind for 6 min 5 s, 17,873 writes waiting, while the recorder was saving to the database"
    line = "351966|364521|17873|saving"
    assert _recorder_words("", line) == words
    assert _recorder_words("", line + "|cover.porch|16900|17400") == words + "; 16,900 of 17,400 changes came from cover.porch"
    assert _recorder_words("", line + "|i:hue|16900|17400", {"hue": "Philips Hue"}) == (
        words + "; 16,900 of 17,400 changes came from Philips Hue"
    )
    assert _recorder_words("", line + "|e:busy_remote|16900|17400") == words + "; 16,900 of 17,400 changes were busy_remote events"
