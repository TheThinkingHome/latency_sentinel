# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_database.py, Version: 0.1.0 (2026-12-24), build 3

"""The database: where it lives, what it keeps, when it writes, how long
it keeps it, and what happens to a damaged file, a backup and a removal
(rules STOR-03 to STOR-14)."""

from __future__ import annotations

import sqlite3
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.latency_sentinel import backup
from custom_components.latency_sentinel.cause import Cause
from custom_components.latency_sentinel.const import DOMAIN, NAME
from custom_components.latency_sentinel.database import (
    DAMAGED_PREFIX,
    FILE,
    FOLDER,
    LAYOUT_VERSION,
    READABLE_FROM_KEY,
    READABLE_FROM_LAYOUT,
    Batch,
    DayRecord,
    StallDatabase,
    StoredStall,
)
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics
from custom_components.latency_sentinel.events import Happening

# These tests say which stalls there were; the machine adds none of its own.
pytestmark = pytest.mark.usefixtures("only_told_stalls")

SLOW = Cause("slow_one", "slowlib", ("slow_one/__init__.py:12 crunch",), 3)
WORST = "sensor.latency_sentinel_worst_stall_today"
LAST = "sensor.latency_sentinel_last_stall"


def _file(hass: HomeAssistant) -> Path:
    return Path(hass.config.path(FOLDER)) / FILE


def _rows(hass: HomeAssistant, query: str) -> list[tuple]:
    with sqlite3.connect(_file(hass)) as connection:
        return connection.execute(query).fetchall()


async def _set_up(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title=NAME)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _next_hour(minutes: int):
    """A time past the top of the next hour, the case that once made the
    quiet-house test depend on the time of day it ran."""
    top = dt_util.utcnow().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    return top + timedelta(minutes=minutes)


async def _restart(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_the_file_is_in_its_own_folder_in_the_config_folder(hass: HomeAssistant, loaded_entry) -> None:
    assert _file(hass).is_file()
    assert _file(hass).parent.parent == Path(hass.config.config_dir)
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]


async def test_a_stall_survives_a_restart(hass: HomeAssistant, loaded_entry) -> None:
    loaded_entry.runtime_data.record_stall(0.41, SLOW)
    await _restart(hass, loaded_entry)
    watch = loaded_entry.runtime_data
    assert watch.today.stalls == 1
    assert watch.today.worst_seconds == 0.41
    assert watch.last_stall.cause == SLOW
    assert float(hass.states.get(WORST).state) == 0.41
    assert hass.states.get(LAST).attributes["cause"] == "slow_one"


async def test_each_stall_is_written_once(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    watch.record_stall(0.2, SLOW)
    await hass.async_block_till_done()
    await watch.async_write()
    await watch.async_write()
    watch.record_stall(0.3, SLOW)
    await watch.async_write()
    assert _rows(hass, "SELECT seconds FROM stalls ORDER BY id") == [(0.2,), (0.3,)]
    assert _rows(hass, "SELECT integration, stalls, worst_seconds, total_seconds FROM daily_totals") == [
        ("slow_one", 2, 0.3, 0.5)
    ]


def _only_the_interval_timer(watch) -> None:
    """Stop the hourly and midnight timers, so a test that moves the
    clock on sees the Storage Write Interval alone, whatever the time of
    day it runs at."""
    for name in ("_unsub_own_cost", "_unsub_midnight"):
        unsub = getattr(watch, name)
        if unsub is not None:
            unsub()
            setattr(watch, name, None)


async def test_a_quiet_house_waits_for_the_hour(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    _only_the_interval_timer(watch)
    writes = watch.database.writes
    async_fire_time_changed(hass, _next_hour(minutes=6))
    await hass.async_block_till_done()
    assert watch.database.writes == writes


async def test_new_stalls_are_written_at_the_storage_write_interval(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    _only_the_interval_timer(watch)
    watch.record_stall(0.25, SLOW)
    async_fire_time_changed(hass, _next_hour(minutes=6))
    await hass.async_block_till_done()
    assert _rows(hass, "SELECT seconds FROM stalls") == [(0.25,)]
    assert watch.database.last_saved is not None


async def test_writing_never_runs_on_the_event_loop(hass: HomeAssistant, loaded_entry) -> None:
    database = loaded_entry.runtime_data.database
    threads: list[threading.Thread] = []
    write = database._write_sync

    def watched(*args):
        threads.append(threading.current_thread())
        return write(*args)

    database._write_sync = watched
    loaded_entry.runtime_data.record_stall(0.2, SLOW)
    await loaded_entry.runtime_data.async_write()
    assert threads and threading.main_thread() not in threads


async def test_its_writes_count_in_its_own_cost(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    before = watch.own_processor_seconds()
    watch.record_stall(0.2, SLOW)
    await watch.async_write()
    assert watch.database.write_processor_seconds > 0
    assert watch.own_processor_seconds() > before
    assert watch.cost()["database_writes"]["writes"] >= 1


async def test_yesterday_is_written_at_midnight(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    yesterday = dt_util.now().date() - timedelta(days=1)
    watch.today_date = yesterday
    watch.today.checks = 86400
    watch._midnight(dt_util.now())
    await hass.async_block_till_done()
    assert _rows(hass, f"SELECT checks FROM days WHERE local_date = '{yesterday.isoformat()}'") == [(86400,)]
    assert watch.today_date == dt_util.now().date()


async def test_old_records_are_trimmed(hass: HomeAssistant, loaded_entry) -> None:
    database = loaded_entry.runtime_data.database
    today = dt_util.now().date()

    def stall_on(days_ago: int) -> StoredStall:
        day = (today - timedelta(days=days_ago)).isoformat()
        return StoredStall(day, f"{day}T12:00:00+00:00", 0.2, False, "watchdog", "slow_one", None, [], 1)

    def day_on(days_ago: int) -> DayRecord:
        return DayRecord((today - timedelta(days=days_ago)).isoformat(), 10, [10, 0, 0, 0, 0, 0, 0, 0, 0, 0], 0.1)

    await database.async_write(
        Batch([stall_on(13), stall_on(14), stall_on(364), stall_on(365)], [day_on(364), day_on(365)])
    )
    kept = {row[0] for row in _rows(hass, "SELECT local_date FROM stalls")}
    assert kept == {(today - timedelta(days=13)).isoformat()}
    totals = {row[0] for row in _rows(hass, "SELECT local_date FROM daily_totals")}
    assert (today - timedelta(days=364)).isoformat() in totals
    assert (today - timedelta(days=365)).isoformat() not in totals
    assert _rows(hass, "SELECT local_date FROM days") == [((today - timedelta(days=364)).isoformat(),)]


async def test_a_damaged_file_is_set_aside_and_a_new_one_started(hass: HomeAssistant) -> None:
    _file(hass).parent.mkdir(parents=True)
    _file(hass).write_bytes(b"this is not a database" * 100)
    entry = await _set_up(hass)
    aside = list(_file(hass).parent.glob(f"{DAMAGED_PREFIX}*"))
    assert len(aside) == 1
    assert aside[0].read_bytes().startswith(b"this is not a database")
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]
    data = await async_get_config_entry_diagnostics(hass, entry)
    assert data["database"]["damaged_files_set_aside"] == 1


async def test_a_file_from_a_later_version_is_set_aside_unread(hass: HomeAssistant) -> None:
    _file(hass).parent.mkdir(parents=True)
    with sqlite3.connect(_file(hass)) as connection:
        connection.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        connection.execute("INSERT INTO meta VALUES ('layout', ?)", (str(LAYOUT_VERSION + 1),))
    connection.close()
    await _set_up(hass)
    assert len(list(_file(hass).parent.glob(f"{DAMAGED_PREFIX}*"))) == 1
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]


async def test_writes_wait_for_a_backup(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await backup.async_pre_backup(hass)
    watch.record_stall(0.3, SLOW)
    await watch.async_write()
    assert _rows(hass, "SELECT COUNT(*) FROM stalls") == [(0,)]
    assert watch.database.write_waiting
    await backup.async_post_backup(hass)
    assert _rows(hass, "SELECT seconds FROM stalls") == [(0.3,)]
    assert not watch.database.write_waiting


async def test_removing_it_deletes_the_file_and_keeps_damaged_ones(hass: HomeAssistant, loaded_entry) -> None:
    folder = _file(hass).parent
    (folder / f"{DAMAGED_PREFIX}20261203T120000Z").write_bytes(b"old")
    assert await hass.config_entries.async_remove(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert not _file(hass).exists()
    assert [path.name for path in folder.iterdir()] == [f"{DAMAGED_PREFIX}20261203T120000Z"]


async def test_removing_it_with_nothing_set_aside_removes_the_folder(hass: HomeAssistant, loaded_entry) -> None:
    assert await hass.config_entries.async_remove(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert not _file(hass).parent.exists()


async def test_the_diagnostics_say_when_it_last_saved(hass: HomeAssistant, loaded_entry) -> None:
    loaded_entry.runtime_data.record_stall(0.2, SLOW)
    await loaded_entry.runtime_data.async_write()
    data = (await async_get_config_entry_diagnostics(hass, loaded_entry))["database"]
    assert data["path"] == "/config/latency_sentinel/latency_sentinel.db"
    assert data["last_saved_utc"].endswith("+00:00")
    assert data["stalls_kept"] == 1
    assert data["bytes"] > 0


async def test_a_closed_database_writes_nothing(hass: HomeAssistant) -> None:
    database = StallDatabase(hass)
    assert not await database.async_write(Batch())
    assert database.write_waiting


async def test_held_stalls_are_written_on_the_hour(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    watch.record_stall(0.2, SLOW)
    watch._on_minute(dt_util.as_utc(dt_util.now().replace(minute=0, second=0, microsecond=0)))
    await hass.async_block_till_done()
    assert _rows(hass, "SELECT seconds FROM stalls") == [(0.2,)]


async def test_held_stalls_are_written_when_home_assistant_stops(hass: HomeAssistant, loaded_entry) -> None:
    loaded_entry.runtime_data.record_stall(0.2, SLOW)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()
    assert _rows(hass, "SELECT seconds FROM stalls") == [(0.2,)]


async def test_the_last_save_time_survives_a_restart(hass: HomeAssistant, loaded_entry) -> None:
    loaded_entry.runtime_data.record_stall(0.2, SLOW)
    await loaded_entry.runtime_data.async_write()
    saved = loaded_entry.runtime_data.database.last_saved
    await _restart(hass, loaded_entry)
    data = (await async_get_config_entry_diagnostics(hass, loaded_entry))["database"]
    assert data["last_saved_utc"] is not None
    assert data["last_saved_utc"] >= saved.isoformat()
    assert data["writes_since_loaded"] == 0


async def test_a_file_of_the_first_layout_is_brought_up_to_date(hass: HomeAssistant) -> None:
    _file(hass).parent.mkdir(parents=True)
    with sqlite3.connect(_file(hass)) as connection:
        connection.executescript(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
            "INSERT INTO meta VALUES ('layout', '1');"
            "CREATE TABLE stalls (id INTEGER PRIMARY KEY, local_date TEXT NOT NULL, ended_utc TEXT NOT NULL,"
            " seconds REAL NOT NULL, during_start_up INTEGER NOT NULL, seen_by TEXT NOT NULL, integration TEXT,"
            " library TEXT, where_lines TEXT NOT NULL, snapshots INTEGER NOT NULL);"
        )
        today = dt_util.now().date().isoformat()
        connection.execute(
            "INSERT INTO stalls (local_date, ended_utc, seconds, during_start_up, seen_by, integration, library,"
            " where_lines, snapshots) VALUES (?, ?, 0.41, 0, 'watchdog', 'slow_one', NULL, '[]', 1)",
            (today, dt_util.utcnow().isoformat()),
        )
    connection.close()
    entry = await _set_up(hass)
    assert not list(_file(hass).parent.glob(f"{DAMAGED_PREFIX}*"))
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]
    assert _rows(hass, "SELECT COUNT(*) FROM automation_runs") == [(0,)]
    assert [stall.seconds for stall in entry.runtime_data.today_stalls] == [0.41]


async def test_a_file_of_the_second_layout_is_brought_up_to_date(hass: HomeAssistant) -> None:
    _file(hass).parent.mkdir(parents=True)
    today = dt_util.now().date().isoformat()
    started = dt_util.utcnow().isoformat()
    with sqlite3.connect(_file(hass)) as connection:
        connection.executescript(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
            "INSERT INTO meta VALUES ('layout', '2');"
            "CREATE TABLE automation_runs (id INTEGER PRIMARY KEY, local_date TEXT NOT NULL,"
            " entity_id TEXT NOT NULL, name TEXT NOT NULL, started_utc TEXT NOT NULL, own_seconds REAL NOT NULL,"
            " normal_seconds REAL, late INTEGER NOT NULL, trigger_seconds REAL, conditions_seconds REAL NOT NULL,"
            " actions_seconds REAL NOT NULL, waiting_seconds REAL NOT NULL, slowest_path TEXT, slowest_kind TEXT,"
            " slowest_seconds REAL, held_up_by TEXT NOT NULL);"
        )
        for late, held_up_by in ((0, '["slow_one"]'), (1, "[]")):
            connection.execute(
                "INSERT INTO automation_runs (local_date, entity_id, name, started_utc, own_seconds, normal_seconds,"
                " late, trigger_seconds, conditions_seconds, actions_seconds, waiting_seconds, slowest_path,"
                " slowest_kind, slowest_seconds, held_up_by) VALUES (?, 'automation.test', 'Test', ?, 1.0, NULL,"
                " ?, 0.0, 0.0, 1.0, 0.0, 'action/0', 'test.slow', 1.0, ?)",
                (today, started, late, held_up_by),
            )
    connection.close()
    entry = await _set_up(hass)
    assert not list(_file(hass).parent.glob(f"{DAMAGED_PREFIX}*"))
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]
    assert _rows(hass, "SELECT stalled, delayed_by, delaying, slowest_at_most FROM automation_runs ORDER BY id") == [
        (1, '["slow_one"]', "[]", 0),
        (0, "[]", "[]", 0),
    ]
    automations = entry.runtime_data.automations
    assert automations.runs_today == 2
    assert automations.stalled_today == 1
    assert automations.last_stalled.delayed_by == ["slow_one"]


async def test_a_file_of_the_third_layout_is_brought_up_to_date(hass: HomeAssistant) -> None:
    _file(hass).parent.mkdir(parents=True)
    today = dt_util.now().date().isoformat()
    with sqlite3.connect(_file(hass)) as connection:
        connection.executescript(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
            "INSERT INTO meta VALUES ('layout', '3');"
            "CREATE TABLE automation_runs (id INTEGER PRIMARY KEY, local_date TEXT NOT NULL,"
            " entity_id TEXT NOT NULL, name TEXT NOT NULL, started_utc TEXT NOT NULL, own_seconds REAL NOT NULL,"
            " normal_seconds REAL, stalled INTEGER NOT NULL, trigger_seconds REAL, conditions_seconds REAL NOT NULL,"
            " actions_seconds REAL NOT NULL, waiting_seconds REAL NOT NULL, slowest_path TEXT, slowest_kind TEXT,"
            " slowest_seconds REAL, delayed_by TEXT NOT NULL, delaying TEXT NOT NULL DEFAULT '[]',"
            " slowest_at_most INTEGER NOT NULL DEFAULT 0);"
        )
        connection.execute(
            "INSERT INTO automation_runs (local_date, entity_id, name, started_utc, own_seconds, normal_seconds,"
            " stalled, trigger_seconds, conditions_seconds, actions_seconds, waiting_seconds, slowest_path,"
            " slowest_kind, slowest_seconds, delayed_by) VALUES (?, 'automation.test', 'Test', ?, 1.0, NULL,"
            " 0, 0.0, 0.0, 1.0, 0.0, 'action/0', 'test.slow', 1.0, '[]')",
            (today, dt_util.utcnow().isoformat()),
        )
    connection.close()
    entry = await _set_up(hass)
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]
    assert _rows(hass, "SELECT run_kind, called_by, inside_kind FROM automation_runs") == [("automation", None, None)]
    assert entry.runtime_data.automations.runs_today == 1


async def test_a_file_of_the_fifth_layout_is_brought_up_to_date(hass: HomeAssistant) -> None:
    """A stall kept before the look was kept reads back with none in the
    file and the finest look in memory (rules STOR-10, BUD-04)."""
    _file(hass).parent.mkdir(parents=True)
    today = dt_util.now().date().isoformat()
    with sqlite3.connect(_file(hass)) as connection:
        connection.executescript(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
            "INSERT INTO meta VALUES ('layout', '5');"
            "CREATE TABLE stalls (id INTEGER PRIMARY KEY, local_date TEXT NOT NULL, ended_utc TEXT NOT NULL,"
            " seconds REAL NOT NULL, during_start_up INTEGER NOT NULL, seen_by TEXT NOT NULL, integration TEXT,"
            " library TEXT, where_lines TEXT NOT NULL, snapshots INTEGER NOT NULL);"
        )
        connection.execute(
            "INSERT INTO stalls (local_date, ended_utc, seconds, during_start_up, seen_by, integration, library,"
            " where_lines, snapshots) VALUES (?, ?, 0.4, 0, 'watchdog', 'slow_one', NULL, '[]', 3)",
            (today, dt_util.utcnow().isoformat()),
        )
    connection.close()
    entry = await _set_up(hass)
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]
    assert _rows(hass, "SELECT look_seconds FROM stalls") == [(None,)]
    assert _rows(hass, "SELECT COUNT(*) FROM budget_steps") == [(0,)]
    (stall,) = entry.runtime_data.today_stalls
    assert stall.look_seconds == 0.1
    assert stall.cause.integration == "slow_one"


async def test_a_stall_keeps_its_look_across_a_restart(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    watch.watchdog.look_seconds = 0.2
    watch.record_stall(0.4, SLOW)
    await _restart(hass, loaded_entry)
    (stall,) = loaded_entry.runtime_data.today_stalls
    assert stall.look_seconds == 0.2
    assert _rows(hass, "SELECT look_seconds FROM stalls") == [(0.2,)]


async def test_budget_steps_are_kept_fourteen_days(hass: HomeAssistant, loaded_entry) -> None:
    from custom_components.latency_sentinel.budget import BudgetStep

    database = loaded_entry.runtime_data.database
    now = dt_util.utcnow()

    def step_on(days_ago: int) -> BudgetStep:
        return BudgetStep(now - timedelta(days=days_ago), "down", 1, 0.1, "stalled runs only", 30.0, 150.0)

    await database.async_write(Batch(steps=[step_on(13), step_on(14)]))
    kept = {row[0] for row in _rows(hass, "SELECT local_date FROM budget_steps")}
    assert kept == {step_on(13).local_date}


async def test_a_script_run_and_its_caller_survive_a_restart(hass: HomeAssistant) -> None:
    from custom_components.latency_sentinel.automations import AutomationRun, Step

    entry = await _set_up(hass)
    watch = entry.runtime_data
    now = dt_util.utcnow()
    inside = Step("sequence/0", "camera.record", 8.0)
    automation = AutomationRun(
        "automation.test", "Test", now, 0.0, 0.0, 9.0, 0.0, 9.0, Step("action/0", "script.camera", 8.5, False, inside)
    )
    automation.slowest_steps = [automation.slowest]
    script = AutomationRun(
        "script.camera", "Camera", now, None, 0.0, 8.5, 0.0, 8.5, inside, kind="script", called_by="automation.test"
    )
    watch.automations.unwritten.extend([script, automation])
    await watch.async_write()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    automations = entry.runtime_data.automations
    assert automations.runs_today == 1
    assert automations.scripts_today == 1
    assert automations.slowest_today.entity_id == "automation.test"
    assert automations.slowest_today.slowest.inside.kind == "camera.record"
    assert [step.kind for step in automations.slowest_today.slowest_steps] == ["script.camera"]


async def test_the_steps_inside_called_scripts_survive_a_restart(hass: HomeAssistant) -> None:
    """Each of a run's longest steps keeps the step inside a script it
    waited for, however deep, after a restart, as before it (rules
    AUTO-09, STOR-04)."""
    from custom_components.latency_sentinel.automations import AutomationRun, Step

    entry = await _set_up(hass)
    watch = entry.runtime_data
    deepest = Step("sequence/2", "llmvision.image_analyzer", 5.1)
    middle = Step("sequence/5", "script.snapshot_check", 5.2, False, deepest)
    first = Step("action/0/parallel/0/sequence/0", "script.front_door_snapshot", 6.5, False, middle)
    second = Step("action/5/then/0", "script.video_check", 6.0, True, Step("sequence/2", "llmvision.video_analyzer", 5.9))
    run = AutomationRun("automation.test", "Test", dt_util.utcnow(), 0.0, 0.0, 9.0, 0.0, 9.0, first)
    run.slowest_steps = [first, second]
    before = [step.as_dict() for step in run.slowest_steps]
    watch.automations.unwritten.append(run)
    await watch.async_write()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    restored = entry.runtime_data.automations.slowest_today
    assert [step.as_dict() for step in restored.slowest_steps] == before
    assert restored.slowest.as_dict() == before[0]


async def test_steps_stored_before_the_inside_was_kept_are_still_read(hass: HomeAssistant) -> None:
    entry = await _set_up(hass)
    await hass.config_entries.async_unload(entry.entry_id)
    today = dt_util.now().date().isoformat()
    connection = sqlite3.connect(_file(hass))
    with connection:
        connection.execute(
            "INSERT INTO automation_runs (local_date, entity_id, name, started_utc, own_seconds, normal_seconds,"
            " stalled, trigger_seconds, conditions_seconds, actions_seconds, waiting_seconds, slowest_path,"
            " slowest_kind, slowest_seconds, delayed_by, inside_path, inside_kind, inside_seconds, slowest_steps)"
            " VALUES (?, 'automation.test', 'Test', ?, 9.0, NULL, 0, 0.0, 0.0, 9.0, 0.0, 'action/0', 'script.camera',"
            " 8.5, '[]', 'sequence/0', 'camera.record', 8.0, ?)",
            (today, dt_util.utcnow().isoformat(), '[["action/0", "script.camera", 8.5, false]]'),
        )
    connection.close()
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    restored = entry.runtime_data.automations.slowest_today
    assert [step.kind for step in restored.slowest_steps] == ["script.camera"]
    # The step inside the script comes from the run's own columns.
    assert restored.slowest.inside.kind == "camera.record"
    assert restored.slowest_steps[0].inside.kind == "camera.record"


async def test_a_file_of_the_eighth_layout_is_brought_up_to_date(hass: HomeAssistant) -> None:
    """A file kept before "at most" trigger times and before pile-ups:
    its runs and stalls read back unchanged, each run's trigger time
    exact and each stall with nothing waiting, and new ones keep both
    (rules STOR-10, AUTO-10, LOOP-12)."""
    entry = await _set_up(hass)
    watch = entry.runtime_data
    watch.record_stall(0.4, SLOW)
    await watch.async_write()
    assert await hass.config_entries.async_unload(entry.entry_id)
    with sqlite3.connect(_file(hass)) as connection:
        connection.execute("ALTER TABLE stalls DROP COLUMN waiting_peak")
        connection.execute("ALTER TABLE automation_runs DROP COLUMN trigger_at_most")
        connection.execute("UPDATE meta SET value = '8' WHERE key = 'layout'")
    connection.close()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]
    assert _rows(hass, "SELECT seconds, waiting_peak FROM stalls") == [(0.4, None)]
    watch = entry.runtime_data
    (kept,) = watch.today_stalls
    assert kept.waiting_peak is None and kept.cause == SLOW
    watch.record_stall(0.3, Cause("mqtt", None, ("mqtt: 40 waiting",), 0), seen_by="queue", waiting_peak=40)
    await watch.async_write()
    assert _rows(hass, "SELECT seen_by, waiting_peak FROM stalls ORDER BY id") == [("watchdog", None), ("queue", 40)]


async def test_a_file_of_the_eleventh_layout_is_brought_up_to_date(hass: HomeAssistant) -> None:
    """A file kept before Device Sentinel's answers were kept: its stalls
    read back unchanged, and the answers' tables are made (rule STOR-10)."""
    entry = await _set_up(hass)
    watch = entry.runtime_data
    watch.record_stall(0.4, SLOW)
    await watch.async_write()
    assert await hass.config_entries.async_unload(entry.entry_id)
    with sqlite3.connect(_file(hass)) as connection:
        connection.execute("DROP TABLE answers")
        connection.execute("DROP TABLE answer_days")
        connection.execute("UPDATE meta SET value = '11' WHERE key = 'layout'")
    connection.close()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]
    assert _rows(hass, "SELECT seconds FROM stalls") == [(0.4,)]
    assert _rows(hass, "SELECT COUNT(*) FROM answers") == [(0,)]
    assert _rows(hass, "SELECT COUNT(*) FROM answer_days") == [(0,)]


async def test_a_file_of_the_twelfth_layout_is_brought_up_to_date(hass: HomeAssistant) -> None:
    """A file kept before the budget's first step: each step it kept
    reads back as watching at every look, the only way there was then
    (rule STOR-10)."""
    entry = await _set_up(hass)
    watch = entry.runtime_data
    await watch.async_write()
    assert await hass.config_entries.async_unload(entry.entry_id)
    today = dt_util.now().date().isoformat()
    with sqlite3.connect(_file(hass)) as connection:
        connection.execute("ALTER TABLE budget_steps DROP COLUMN watching")
        connection.execute(
            "INSERT INTO budget_steps (local_date, at_utc, happened, level, look_seconds, automation_timing,"
            " seconds_per_hour, budget_used_percent) VALUES (?, ?, 'down', 1, 0.1, 'stalled runs only', 30.0, 150.0)",
            (today, dt_util.utcnow().isoformat()),
        )
        connection.execute("UPDATE meta SET value = '12' WHERE key = 'layout'")
    connection.close()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]
    assert _rows(hass, "SELECT happened, watching FROM budget_steps ORDER BY id")[0] == ("down", "every look")
    (step, *_rest) = entry.runtime_data.budget.steps_today
    assert (step.level, step.watching) == (1, "every look")


async def test_a_file_of_the_thirteenth_layout_is_brought_up_to_date(hass: HomeAssistant) -> None:
    """A file kept before what a stall was working on was kept: its
    stalls read back with nothing named, and a new stall keeps its name
    (rules CAUSE-09, STOR-10)."""
    from custom_components.latency_sentinel.cause import Cause  # noqa: PLC0415

    entry = await _set_up(hass)
    watch = entry.runtime_data
    watch.record_stall(0.4, SLOW)
    await watch.async_write()
    assert await hass.config_entries.async_unload(entry.entry_id)
    with sqlite3.connect(_file(hass)) as connection:
        connection.execute("ALTER TABLE stalls DROP COLUMN working_on")
        connection.execute("UPDATE meta SET value = '13' WHERE key = 'layout'")
    connection.close()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]
    assert _rows(hass, "SELECT seconds, working_on FROM stalls") == [(0.4, None)]
    watch = entry.runtime_data
    watch.record_stall(0.5, Cause("command_line", None, ("command_line/sensor.py:150 in _async_update",), 2,
                                  "entity:sensor.garage_temperature"))
    await watch.async_write()
    assert _rows(hass, "SELECT working_on FROM stalls ORDER BY id")[-1] == ("entity:sensor.garage_temperature",)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    (kept, *_rest) = [s for s in entry.runtime_data.today_stalls if s.seconds == 0.5]
    assert kept.cause.working_on == "entity:sensor.garage_temperature", "read back after a restart"


async def test_a_file_of_the_fourteenth_layout_is_brought_up_to_date(hass: HomeAssistant) -> None:
    """A file kept before what set off a run and what held it were kept:
    its runs read back with neither (rules AUTO-11, STOR-10)."""
    from custom_components.latency_sentinel.automations import AutomationRun

    entry = await _set_up(hass)
    watch = entry.runtime_data
    run = AutomationRun("automation.a", "A", dt_util.utcnow(), 0.0, 0.0, 0.5, 0.0, 0.5, None, delayed_by=["hue"])
    watch.automations.unwritten.append(run)
    await watch.async_write()
    assert await hass.config_entries.async_unload(entry.entry_id)
    with sqlite3.connect(_file(hass)) as connection:
        connection.execute("ALTER TABLE automation_runs DROP COLUMN trigger_source")
        connection.execute("ALTER TABLE automation_runs DROP COLUMN held")
        connection.execute("UPDATE meta SET value = '14' WHERE key = 'layout'")
    connection.close()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]
    assert _rows(hass, "SELECT entity_id, trigger_source, held FROM automation_runs") == [("automation.a", "", "[]")]


async def test_a_file_of_the_fifteenth_layout_is_brought_up_to_date(hass: HomeAssistant) -> None:
    """A file kept before every command was kept: it gains the commands
    table, empty, and keeps all it held (rules LOOP-19, STOR-10)."""
    entry = await _set_up(hass)
    watch = entry.runtime_data
    from custom_components.latency_sentinel.responses import Answer

    now = dt_util.utcnow()
    watch.responses.unwritten.append(Answer(
        dt_util.as_local(now).date().isoformat(), now.isoformat(), "light.porch", "dev1", "zha", "light.turn_on",
        "confirmed", "", 30, 300, 310, None, 0, "", True, "", False, False, 0, 0,
    ))
    await watch.async_write()
    assert await hass.config_entries.async_unload(entry.entry_id)
    with sqlite3.connect(_file(hass)) as connection:
        connection.execute("DROP TABLE commands")
        connection.execute("UPDATE meta SET value = '15' WHERE key = 'layout'")
    connection.close()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]
    assert _rows(hass, "SELECT COUNT(*) FROM commands") == [(0,)]
    assert _rows(hass, "SELECT entity_id FROM answers") == [("light.porch",)]


async def test_a_file_of_the_sixteenth_layout_is_brought_up_to_date(hass: HomeAssistant) -> None:
    """A file kept before commands kept their step and Device Sentinel's
    state: its commands gain both, empty, and keep all they held (rules
    LOOP-19, LOOP-20, STOR-10)."""
    from custom_components.latency_sentinel.commands import KeptCommand

    entry = await _set_up(hass)
    watch = entry.runtime_data
    now = dt_util.utcnow()
    watch.commands.unwritten.append(KeptCommand(
        dt_util.as_local(now).date().isoformat(), now.isoformat(), "light.porch", "dev1", "zha", "light.turn_on",
        "automation.porch", 40, 5, 20, 0, "", False,
    ))
    await watch.async_write()
    assert await hass.config_entries.async_unload(entry.entry_id)
    with sqlite3.connect(_file(hass)) as connection:
        connection.execute("ALTER TABLE commands DROP COLUMN step")
        connection.execute("ALTER TABLE commands DROP COLUMN device_state")
        connection.execute("UPDATE meta SET value = '16' WHERE key = 'layout'")
    connection.close()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION),)]
    assert _rows(hass, "SELECT entity_id, step, device_state FROM commands") == [("light.porch", "", "")]


async def test_commands_are_kept_fourteen_days(hass: HomeAssistant) -> None:
    """A command older than 14 days is removed at the next write; today's
    counts by integration are read back from those kept (rules LOOP-19,
    STOR-06, STOR-08)."""
    from custom_components.latency_sentinel.commands import KeptCommand

    entry = await _set_up(hass)
    watch = entry.runtime_data
    now = dt_util.utcnow()
    old = now - timedelta(days=15)

    def kept(at, held: int = 0) -> KeptCommand:
        return KeptCommand(
            dt_util.as_local(at).date().isoformat(), at.isoformat(), "light.porch", "dev1", "zha", "light.turn_on",
            "person", 40 + held, 10, 20, held, "hue" if held else "", False,
        )

    watch.commands.unwritten.extend([kept(old), kept(now), kept(now, held=600)])
    await watch.async_write()
    assert watch.commands.unwritten == []
    assert _rows(hass, "SELECT local_date FROM commands ORDER BY id") == [
        (dt_util.as_local(now).date().isoformat(),)
    ] * 2
    days = await watch.database.async_load_command_days(dt_util.now().date())
    assert (days["zha"].commands, days["zha"].held, days["zha"].longest_seconds) == (2, 1, 0.64)
    summary = await watch.database.async_summary()
    assert summary["commands_kept"] == 2


async def test_each_automations_normal_is_read_from_its_newest_runs(hass: HomeAssistant) -> None:
    """Each automation's newest runs, oldest first, at most the number a
    normal is taken from, read by its index (rule AUTO-06)."""
    from custom_components.latency_sentinel.automations import RUNS_FOR_NORMAL  # noqa: PLC0415

    entry = await _set_up(hass)
    await hass.config_entries.async_unload(entry.entry_id)
    day = (dt_util.now() - timedelta(days=1)).date().isoformat()
    counts = {"automation.often": RUNS_FOR_NORMAL + 7, "automation.rarely": 3}
    connection = sqlite3.connect(_file(hass))
    with connection:
        for number in range(max(counts.values())):
            for entity_id, count in counts.items():
                if number < count:
                    connection.execute(
                        "INSERT INTO automation_runs (local_date, entity_id, name, started_utc, own_seconds,"
                        " normal_seconds, stalled, trigger_seconds, conditions_seconds, actions_seconds,"
                        " waiting_seconds, delayed_by) VALUES (?, ?, 'Test', ?, ?, NULL, 0, 0.0, 0.0, 0.0, 0.0, '[]')",
                        (day, entity_id, dt_util.utcnow().isoformat(), number + (0.5 if entity_id.endswith("y") else 0)),
                    )
    connection.close()
    database = StallDatabase(hass)
    await database.async_open()
    try:
        normals, today = await database.async_load_automations(dt_util.now().date())
    finally:
        await database.async_close()
    assert today == []
    assert normals == {
        "automation.often": [float(n) for n in range(7, RUNS_FOR_NORMAL + 7)],
        "automation.rarely": [0.5, 1.5, 2.5],
    }


def _plant_stalls(hass: HomeAssistant, start_ups: list[bool]) -> list[str]:
    """Today's stalls written straight into the file, one a second, each
    `seconds` its number, the newest last; their end times returned."""
    day = dt_util.now().date().isoformat()
    first = dt_util.utcnow() - timedelta(seconds=len(start_ups) + 5)
    ends = [(first + timedelta(seconds=n)).isoformat() for n in range(len(start_ups))]
    connection = sqlite3.connect(_file(hass))
    with connection:
        connection.executemany(
            "INSERT INTO stalls (local_date, ended_utc, seconds, during_start_up, seen_by, integration, library,"
            " where_lines, snapshots) VALUES (?, ?, ?, ?, 'watchdog', 'slow_one', NULL, '[\"slow_one/x.py:1 f\"]', 1)",
            [(day, end, float(n), int(start_up)) for n, (end, start_up) in enumerate(zip(ends, start_ups))],
        )
    connection.close()
    return ends


async def _read_today(hass: HomeAssistant):
    database = StallDatabase(hass)
    await database.async_open()
    try:
        return await database.async_load_day(dt_util.now().date())
    finally:
        await database.async_close()


async def test_only_the_stalls_held_are_read_back(hass: HomeAssistant, monkeypatch) -> None:
    """A busy day keeps far more stalls than are held: only the newest
    held are read back, oldest first, and the last stall is the newest
    (rule STOR-08)."""
    from custom_components.latency_sentinel import database as database_module, loop_watch  # noqa: PLC0415

    monkeypatch.setattr(database_module, "STALLS_HELD_PER_DAY", 20, raising=False)
    monkeypatch.setattr(loop_watch, "STALLS_HELD_PER_DAY", 20)
    entry = await _set_up(hass)
    await hass.config_entries.async_unload(entry.entry_id)
    _plant_stalls(hass, [False] * 50)
    _, stalls = await _read_today(hass)
    assert [stall.seconds for stall in stalls] == [float(n) for n in range(30, 50)]
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    watch = entry.runtime_data
    assert [stall.seconds for stall in watch.today_stalls] == [float(n) for n in range(30, 50)]
    assert watch.last_stall.seconds == 49.0


async def test_the_last_stall_is_found_when_every_stall_held_came_at_start_up(
    hass: HomeAssistant, monkeypatch
) -> None:
    """The last stall is never one from start-up, even when every stall
    held back is one (rule STOR-08)."""
    from custom_components.latency_sentinel import database as database_module, loop_watch  # noqa: PLC0415

    monkeypatch.setattr(database_module, "STALLS_HELD_PER_DAY", 20, raising=False)
    monkeypatch.setattr(loop_watch, "STALLS_HELD_PER_DAY", 20)
    entry = await _set_up(hass)
    await hass.config_entries.async_unload(entry.entry_id)
    _plant_stalls(hass, [False] * 30 + [True] * 20)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    watch = entry.runtime_data
    assert len(watch.today_stalls) == 20
    assert all(stall.during_start_up for stall in watch.today_stalls)
    assert watch.last_stall.seconds == 29.0


async def test_finding_one_stall_reads_only_that_stall(hass: HomeAssistant, monkeypatch) -> None:
    """Details finds a stall by when it ended without reading the whole
    day back (rule DASH-18)."""
    from datetime import datetime  # noqa: PLC0415

    from custom_components.latency_sentinel import database as database_module  # noqa: PLC0415

    entry = await _set_up(hass)
    await hass.config_entries.async_unload(entry.entry_id)
    ends = _plant_stalls(hass, [False] * 200)
    decoded = []
    real = database_module.json

    class Counting:
        @staticmethod
        def loads(text):
            decoded.append(text)
            return real.loads(text)

        def __getattr__(self, name):
            return getattr(real, name)

    monkeypatch.setattr(database_module, "json", Counting())
    database = StallDatabase(hass)
    await database.async_open()
    try:
        found = await database.async_find_stall(datetime.fromisoformat(ends[123]))
        missing = await database.async_find_stall(datetime.fromisoformat(ends[123]) + timedelta(seconds=0.5))
    finally:
        await database.async_close()
    assert found is not None
    assert found.seconds == 123.0
    assert missing is None
    assert len(decoded) <= 2


# ------------------------------------------------ going back a version


def _as_a_newer_version_left_it(hass: HomeAssistant, readable_from: int | None) -> None:
    """The file as a later version might leave it: a newer layout, with a
    column and a table this one does not know."""
    with sqlite3.connect(_file(hass)) as connection:
        connection.execute("ALTER TABLE stalls ADD COLUMN mood TEXT NOT NULL DEFAULT 'unknown'")
        connection.execute("ALTER TABLE automation_runs ADD COLUMN mood TEXT")
        connection.execute("CREATE TABLE moods (id INTEGER PRIMARY KEY)")
        connection.execute("UPDATE stalls SET mood = 'calm'")
        connection.execute("UPDATE meta SET value = ? WHERE key = 'layout'", (str(LAYOUT_VERSION + 3),))
        connection.execute("DELETE FROM meta WHERE key = ?", (READABLE_FROM_KEY,))
        if readable_from is not None:
            connection.execute("INSERT INTO meta VALUES (?, ?)", (READABLE_FROM_KEY, str(readable_from)))
    connection.close()


async def test_going_back_a_version_keeps_the_history(hass: HomeAssistant, loaded_entry) -> None:
    """A newer version's file that says this one can use it is used as it
    is: the history is there, new stalls go beside it, and its own layout
    stays for the newer version to find again (rule STOR-10)."""
    loaded_entry.runtime_data.record_stall(0.3, SLOW)
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    _as_a_newer_version_left_it(hass, LAYOUT_VERSION)
    assert await hass.config_entries.async_setup(loaded_entry.entry_id)
    await hass.async_block_till_done()
    watch = loaded_entry.runtime_data
    assert [stall.seconds for stall in watch.today_stalls] == [0.3]
    watch.record_stall(0.4, SLOW)
    await watch.async_write()
    assert list(_file(hass).parent.glob(f"{DAMAGED_PREFIX}*")) == []
    assert _rows(hass, "SELECT seconds, mood FROM stalls ORDER BY id") == [(0.3, "calm"), (0.4, "unknown")]
    assert _rows(hass, "SELECT value FROM meta WHERE key = 'layout'") == [(str(LAYOUT_VERSION + 3),)]
    assert _rows(hass, f"SELECT value FROM meta WHERE key = '{READABLE_FROM_KEY}'") == [(str(LAYOUT_VERSION),)]


async def test_a_newer_file_this_version_cannot_use_is_still_set_aside(hass: HomeAssistant, loaded_entry) -> None:
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    _as_a_newer_version_left_it(hass, LAYOUT_VERSION + 1)
    assert await hass.config_entries.async_setup(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert len(list(_file(hass).parent.glob(f"{DAMAGED_PREFIX}*"))) == 1


async def test_the_file_says_which_versions_can_use_it(hass: HomeAssistant, loaded_entry) -> None:
    kept = _rows(hass, f"SELECT value FROM meta WHERE key = '{READABLE_FROM_KEY}'")
    assert kept == [(str(READABLE_FROM_LAYOUT),)] and READABLE_FROM_LAYOUT <= LAYOUT_VERSION


# ------------------------------------------- a record that cannot be read


async def test_one_wrong_value_takes_out_its_own_record_alone(
    hass: HomeAssistant, loaded_entry, hass_ws_client, caplog
) -> None:
    """A record with a value of the wrong kind once stopped the set-up,
    a view or the diagnostics. It is taken out, and said; the rest is
    kept and everything opens (rule STOR-14)."""
    watch = loaded_entry.runtime_data
    client = await hass_ws_client(hass)
    for place, (table, column, wrong) in enumerate((
        ("stalls", "where_lines", "0"), ("stalls", "seconds", "x"), ("stalls", "ended_utc", "9999-99-99T00:00:00"),
        ("stalls", "integration", b"\xff"), ("stalls", "local_date", ""), ("stalls", "seconds", float("inf")),
    )):
        caplog.clear()
        watch.record_stall(0.3, SLOW)
        watch.record_stall(0.4, SLOW)
        assert await hass.config_entries.async_unload(loaded_entry.entry_id)
        before = _rows(hass, "SELECT COUNT(*) FROM stalls")[0][0]
        with sqlite3.connect(_file(hass)) as connection:
            connection.execute(f"UPDATE {table} SET {column} = ? WHERE id = (SELECT MAX(id) FROM {table})", (wrong,))
        assert await hass.config_entries.async_setup(loaded_entry.entry_id), (column, wrong)
        await hass.async_block_till_done()
        watch = loaded_entry.runtime_data
        assert _rows(hass, "SELECT COUNT(*) FROM stalls")[0][0] == before - 1, (column, wrong)
        assert watch.database.unreadable_dropped == 1 and "1 record(s)" in caplog.text
        await client.send_json({"id": place + 1, "type": "latency_sentinel/period", "period": "today"})
        assert (await client.receive_json())["success"], (column, wrong)
    assert list(_file(hass).parent.glob(f"{DAMAGED_PREFIX}*")) == []


async def test_a_set_up_time_that_is_no_number_is_left_out(
    hass: HomeAssistant, loaded_entry, hass_ws_client
) -> None:
    """One such stopped every tab; the start is told without it (rule
    STOR-14)."""
    watch = loaded_entry.runtime_data
    now = dt_util.utcnow()
    watch.happenings.unwritten.extend([
        Happening(now, "home_assistant_started"), Happening(now, "slow_set_up", "hue", " "),
        Happening(now, "slow_set_up", "zha", "5.6"),
    ])
    await watch.async_write()
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "latency_sentinel/period", "period": "today"})
    reply = await client.receive_json()
    assert reply["success"], reply
    (started,) = [event["words"] for event in reply["result"]["events"] if event["kind"] == "home_assistant_started"]
    assert started.startswith("Home Assistant started. Slowest to set up: ") and "5.6 s" in started
    assert "hue" not in started.lower()


async def test_a_sound_file_loses_nothing_when_opened(hass: HomeAssistant, loaded_entry) -> None:
    """Every record and key a house writes passes, the empty and the odd
    ones too, and a later version's columns are not judged."""
    watch = loaded_entry.runtime_data
    watch.record_stall(0.3, SLOW)
    watch.record_stall(61.0, Cause(None, None, (), 0), seen_by="held")
    watch.record_stall(0.5, SLOW, cleared_seconds=0.2, waiting_peak=4,
                       outline=[(0, "state", "sensor.a", 0.1)], outline_mode="timed")
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    _as_a_newer_version_left_it(hass, LAYOUT_VERSION)
    tables = [name for (name,) in _rows(hass, "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    before = {table: _rows(hass, f"SELECT COUNT(*) FROM {table}") for table in tables}
    assert before["stalls"] == [(3,)] and before["meta"][0][0] >= 4 and before["days"] == [(1,)]
    assert await hass.config_entries.async_setup(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert loaded_entry.runtime_data.database.unreadable_dropped == 0
    assert {table: _rows(hass, f"SELECT COUNT(*) FROM {table}") for table in tables} == before


async def test_a_file_that_does_not_say_its_layout_is_set_aside(hass: HomeAssistant, loaded_entry) -> None:
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    with sqlite3.connect(_file(hass)) as connection:
        connection.execute("UPDATE meta SET value = '' WHERE key = 'layout'")
    assert await hass.config_entries.async_setup(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert len(list(_file(hass).parent.glob(f"{DAMAGED_PREFIX}*"))) == 1


# ------------------------------------------------ put in order each week


def _fill_and_empty(hass: HomeAssistant, number: int) -> None:
    """A busy spell whose records have since been deleted."""
    with sqlite3.connect(_file(hass)) as connection:
        connection.executemany(
            "INSERT INTO events (local_date, at_utc, kind, subject, detail) VALUES (?, ?, ?, ?, ?)",
            [("2026-01-01", "2026-01-01T00:00:00+00:00", "x", "y", "z" * 200)] * number,
        )
        connection.execute("DELETE FROM events WHERE kind = 'x'")
    connection.close()


async def test_a_file_left_mostly_empty_is_made_smaller_once_a_week(hass: HomeAssistant, loaded_entry) -> None:
    """After a busy spell has aged out its space is given back, and not
    again until a week has passed (rule STOR-13)."""
    watch = loaded_entry.runtime_data
    watch.record_stall(0.3, SLOW)
    await watch.async_write()
    _fill_and_empty(hass, 5000)
    big = _file(hass).stat().st_size
    await watch.database.async_optimise_if_due()
    assert watch.database.last_optimised["rewritten"] is True
    assert _file(hass).stat().st_size < big / 3
    assert _rows(hass, "SELECT seconds FROM stalls") == [(0.3,)]
    _fill_and_empty(hass, 5000)
    again = _file(hass).stat().st_size
    await watch.database.async_optimise_if_due()
    assert _file(hass).stat().st_size == again
    week_ago = (dt_util.now().date() - timedelta(days=7)).isoformat()
    with sqlite3.connect(_file(hass)) as connection:
        connection.execute("UPDATE meta SET value = ? WHERE key = 'optimised_on'", (week_ago,))
    connection.close()
    await watch.database.async_optimise_if_due()
    assert _file(hass).stat().st_size < again / 3
    data = await async_get_config_entry_diagnostics(hass, loaded_entry)
    assert data["database"]["last_put_in_order"]["bytes_before"] == again
    assert data["database"]["put_in_order_on"] == data["database"]["last_put_in_order"]["on"]


async def test_a_file_with_little_empty_is_not_rewritten(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    await watch.database.async_optimise_if_due()
    assert watch.database.last_optimised["rewritten"] is False


async def test_the_file_is_not_put_in_order_during_a_backup(hass: HomeAssistant, loaded_entry) -> None:
    await backup.async_pre_backup(hass)
    await loaded_entry.runtime_data.database.async_optimise_if_due()
    assert loaded_entry.runtime_data.database.last_optimised is None
    await backup.async_post_backup(hass)


async def test_it_is_put_in_order_after_midnight(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    watch._midnight(dt_util.now())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert watch.database.last_optimised is not None and watch.alerts.normals_from is not None
