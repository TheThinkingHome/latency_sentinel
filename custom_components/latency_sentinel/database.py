# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/database.py, Version: 1.5.1 (2026-12-29)

"""Latency Sentinel's own SQLite file: each stall, daily totals, each day,
each automation run, the budget's steps and what happened in Home
Assistant.

Every touch of the file, opening, reading and writing, runs in Home
Assistant's worker threads, never on the event loop, so the file can
never stall the house it watches (rule STOR-05). One write at a time,
each a single transaction, so a power cut loses only what came after the
last write (rule STOR-05). Writes wait while a backup runs
(rule STOR-07).
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import announcements, normals
from .automations import RUNS_FOR_NORMAL, AutomationRun, Step
from .budget import BudgetStep
from .commands import HELD_SECONDS, CommandDay, KeptCommand
from .const import AUTOMATIONS_PAUSED, LOGGER, STALLS_HELD_PER_DAY
from .events import Happening, happenings_from_rows
from .responses import Answer, ResponseDay
from .updates import UpdateDay, update_day_from_row

FOLDER = "latency_sentinel"
FILE = "latency_sentinel.db"
DAMAGED_PREFIX = f"{FILE}.damaged-"

# The layout of the file; a newer one is set aside, never read wrongly,
# and an older one is brought up to date (rule STOR-10). Layout 2 added
# automation runs; layout 3 keeps the stalls during a run as delaying it
# or caused by it; layout 4 keeps script runs beside them; layout 5 keeps
# each run's three longest steps; layout 6 keeps the watchdog's look
# with each stall, and the budget's steps; layout 8 keeps how long Python
# cleared out memory inside a stall; layout 9 keeps whether a run's
# trigger to start is "at most"; layout 10 keeps how much work was
# waiting its turn in a pile-up; layout 11 keeps each integration's
# updates for each day; layout 12 keeps each answer from Device Sentinel
# and each integration's answers for each day; layout 13 keeps how the
# recorder and the worker threads were watched at each budget step, and
# where a stall held each answer; layout 14 keeps the entity or service
# call each stall was working on; layout 15 keeps what set off each
# automation run and each stall that held it; layout 16 keeps every
# command sent to an entity; layout 17 keeps the step that sent each
# command and what Device Sentinel said of its device then.
LAYOUT_VERSION = 19
# The oldest layout whose version of Latency Sentinel can read and write a
# file this one has written: from layout 19 on, a new layout only adds
# columns, tables and keys, each with a default, so going back to an
# older version keeps the history (rule STOR-10). Kept in the file, for
# the older version to read.
READABLE_FROM_LAYOUT = 19
READABLE_FROM_KEY = "readable_from_layout"

# The file is put in order this often, and rewritten smaller only when
# this share of it is empty and the disk has room for a second copy
# twice over (rule STOR-13).
OPTIMISE_EVERY_DAYS = 7
OPTIMISE_EMPTY_SHARE = 0.2
OPTIMISED_KEY = "optimised_on"

T = TypeVar("T")

# The page sends a stall's end to the millisecond; one this close is the
# stall it means (rule DASH-18).
SAME_STALL_SECONDS = 0.002

# How long each record is kept (rule STOR-06).
STALLS_KEPT_DAYS = 14
DAYS_KEPT = 365

LAYOUT = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS stalls (
    id INTEGER PRIMARY KEY,
    local_date TEXT NOT NULL,
    ended_utc TEXT NOT NULL,
    seconds REAL NOT NULL,
    during_start_up INTEGER NOT NULL,
    seen_by TEXT NOT NULL,
    integration TEXT,
    library TEXT,
    where_lines TEXT NOT NULL,
    snapshots INTEGER NOT NULL,
    look_seconds REAL,
    cleared_seconds REAL,
    waiting_peak INTEGER,
    working_on TEXT,
    outline TEXT
);
CREATE INDEX IF NOT EXISTS stalls_by_date ON stalls (local_date);
CREATE TABLE IF NOT EXISTS daily_totals (
    local_date TEXT NOT NULL,
    integration TEXT NOT NULL,
    stalls INTEGER NOT NULL,
    start_up_stalls INTEGER NOT NULL,
    worst_seconds REAL NOT NULL,
    total_seconds REAL NOT NULL,
    PRIMARY KEY (local_date, integration)
);
CREATE TABLE IF NOT EXISTS automation_runs (
    id INTEGER PRIMARY KEY,
    local_date TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    name TEXT NOT NULL,
    started_utc TEXT NOT NULL,
    own_seconds REAL NOT NULL,
    normal_seconds REAL,
    stalled INTEGER NOT NULL,
    trigger_seconds REAL,
    conditions_seconds REAL NOT NULL,
    actions_seconds REAL NOT NULL,
    waiting_seconds REAL NOT NULL,
    slowest_path TEXT,
    slowest_kind TEXT,
    slowest_seconds REAL,
    delayed_by TEXT NOT NULL,
    delaying TEXT NOT NULL DEFAULT '[]',
    slowest_at_most INTEGER NOT NULL DEFAULT 0,
    run_kind TEXT NOT NULL DEFAULT 'automation',
    called_by TEXT,
    inside_path TEXT,
    inside_kind TEXT,
    inside_seconds REAL,
    slowest_steps TEXT NOT NULL DEFAULT '[]',
    trigger_at_most INTEGER NOT NULL DEFAULT 0,
    trigger_source TEXT NOT NULL DEFAULT '',
    held TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS runs_by_automation ON automation_runs (entity_id, id);
CREATE INDEX IF NOT EXISTS runs_by_date ON automation_runs (local_date);
CREATE TABLE IF NOT EXISTS days (
    local_date TEXT PRIMARY KEY,
    checks INTEGER NOT NULL,
    lateness TEXT NOT NULL,
    processor_seconds REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS budget_steps (
    id INTEGER PRIMARY KEY,
    local_date TEXT NOT NULL,
    at_utc TEXT NOT NULL,
    happened TEXT NOT NULL,
    level INTEGER NOT NULL,
    look_seconds REAL NOT NULL,
    automation_timing TEXT NOT NULL,
    seconds_per_hour REAL NOT NULL,
    budget_used_percent REAL NOT NULL,
    watching TEXT NOT NULL DEFAULT 'every look',
    outline TEXT NOT NULL DEFAULT 'timed'
);
CREATE INDEX IF NOT EXISTS budget_steps_by_date ON budget_steps (local_date);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    local_date TEXT NOT NULL,
    at_utc TEXT NOT NULL,
    kind TEXT NOT NULL,
    subject TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_by_date ON events (local_date);
CREATE TABLE IF NOT EXISTS update_days (
    local_date TEXT NOT NULL,
    integration TEXT NOT NULL,
    updates INTEGER NOT NULL,
    failures INTEGER NOT NULL,
    slow INTEGER NOT NULL,
    longest_seconds REAL NOT NULL,
    total_seconds REAL NOT NULL,
    usual_seconds REAL,
    PRIMARY KEY (local_date, integration)
);
CREATE TABLE IF NOT EXISTS answers (
    id INTEGER PRIMARY KEY,
    local_date TEXT NOT NULL,
    sent_utc TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    integration TEXT NOT NULL,
    service TEXT NOT NULL,
    outcome TEXT NOT NULL,
    sent_by TEXT NOT NULL,
    home_ms INTEGER NOT NULL,
    device_ms INTEGER,
    usual_ms INTEGER,
    waited_ms INTEGER,
    held_ms INTEGER,
    held_by TEXT NOT NULL,
    from_set_message INTEGER NOT NULL,
    upstream_down TEXT NOT NULL,
    late INTEGER NOT NULL,
    told INTEGER NOT NULL,
    home_held_ms INTEGER,
    answer_held_ms INTEGER
);
CREATE INDEX IF NOT EXISTS answers_by_date ON answers (local_date);
CREATE TABLE IF NOT EXISTS commands (
    id INTEGER PRIMARY KEY,
    local_date TEXT NOT NULL,
    sent_utc TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    integration TEXT NOT NULL,
    service TEXT NOT NULL,
    sent_by TEXT NOT NULL,
    total_ms INTEGER NOT NULL,
    turn_ms INTEGER NOT NULL,
    running_ms INTEGER NOT NULL,
    held_ms INTEGER NOT NULL,
    held_by TEXT NOT NULL,
    failed INTEGER NOT NULL,
    step TEXT NOT NULL DEFAULT '',
    device_state TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS commands_by_date ON commands (local_date);
CREATE TABLE IF NOT EXISTS answer_days (
    local_date TEXT NOT NULL,
    integration TEXT NOT NULL,
    events INTEGER NOT NULL,
    paired INTEGER NOT NULL,
    confirmed INTEGER NOT NULL,
    no_response INTEGER NOT NULL,
    failed INTEGER NOT NULL,
    superseded INTEGER NOT NULL,
    touched INTEGER NOT NULL,
    touched_under_half_second INTEGER NOT NULL,
    touched_half_to_one_second INTEGER NOT NULL,
    touched_one_second_or_more INTEGER NOT NULL,
    told INTEGER NOT NULL,
    device_ms TEXT NOT NULL,
    PRIMARY KEY (local_date, integration)
);
"""


class LayoutTooNew(sqlite3.DatabaseError):
    """The file was written by a later Latency Sentinel."""


@dataclass(slots=True)
class StoredStall:
    """One stall as the file keeps it."""

    local_date: str
    ended_utc: str
    seconds: float
    during_start_up: bool
    seen_by: str
    integration: str | None
    library: str | None
    where: list[str]
    snapshots: int
    # None for a stall kept before layout 6.
    look_seconds: float | None = None
    # How long Python cleared out memory inside the stall; None when it
    # did not, or for a stall kept before layout 8 (rule CAUSE-08).
    cleared_seconds: float | None = None
    # The most pieces of work seen waiting their turn, for a pile-up;
    # None for any other stall, or one kept before layout 10
    # (rule LOOP-12).
    waiting_peak: int | None = None
    # The entity or service call it was working on; None when none was
    # found, or for a stall kept before layout 14 (rule CAUSE-09).
    working_on: str | None = None
    # For a period's list, where it was as the file keeps it, read into
    # lines only for the stalls listed (rule DASH-06).
    where_kept: str | None = None
    # The timed steps inside it, each [depth, kind, name, seconds]; None
    # when none was timed, or for a stall kept before layout 18
    # (rule CAUSE-11).
    outline: list[list[Any]] | None = None
    # How the outline was taken: timed or sampled (rule CAUSE-11).
    outline_mode: str | None = None

    def where_lines(self) -> list[str]:
        """Where it was: the lines in hand, or those the file keeps."""
        if self.where or not self.where_kept:
            return self.where
        try:
            lines = json.loads(self.where_kept)
        except ValueError:
            return []
        return [line for line in lines if isinstance(line, str)] if isinstance(lines, list) else []


@dataclass(slots=True)
class DayRecord:
    """One day as the file keeps it."""

    local_date: str
    checks: int
    lateness: list[int]
    processor_seconds: float
    stalls: int = 0
    start_up_stalls: int = 0
    worst_seconds: float = 0.0


@dataclass(slots=True)
class Batch:
    """What one write carries: new stalls, and the days' records."""

    stalls: list[StoredStall] = field(default_factory=list)
    days: list[DayRecord] = field(default_factory=list)
    runs: list[AutomationRun] = field(default_factory=list)
    steps: list[BudgetStep] = field(default_factory=list)
    happenings: list[Happening] = field(default_factory=list)
    update_days: list[UpdateDay] = field(default_factory=list)
    answers: list[Answer] = field(default_factory=list)
    answer_days: list[ResponseDay] = field(default_factory=list)
    commands: list[KeptCommand] = field(default_factory=list)
    # Steps found for commands already written: step, local date, sent,
    # entity (rule LOOP-19).
    command_steps: list[tuple[str, str, str, str]] = field(default_factory=list)
    # What Device Sentinel says of each device now (rule LOOP-20).
    device_states: str | None = None


@dataclass(slots=True)
class StoredRunSpan:
    """A run a stall touched, as the dashboard needs it: when it ran and
    which integrations' stalls fell in it (rule DASH-03)."""

    name: str
    began_utc: str
    ended_utc: str
    integrations: list[str]
    # The run's automation or script, so the dashboard can open its traces.
    entity_id: str = ""
    # What set it off, and each stall that held it (rule AUTO-11).
    source: str = ""
    held: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class PeriodRecord:
    """The days of a period read back for the dashboard, oldest first
    (rules DASH-02, DASH-09): the stalls, the runs a stall touched, what
    happened, and whether the budget paused automation timing."""

    stalls: list[StoredStall]
    runs: list[StoredRunSpan]
    happenings: list[Happening]
    timing_paused: bool = False


def _bring_stalls_up_to_date(connection: sqlite3.Connection) -> None:
    """An older layout's stalls given the look, clearing, waiting and
    outline columns, empty, since none was kept with them (rule STOR-10)."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(stalls)")}
    if "look_seconds" not in columns:
        connection.execute("ALTER TABLE stalls ADD COLUMN look_seconds REAL")
    if "cleared_seconds" not in columns:
        connection.execute("ALTER TABLE stalls ADD COLUMN cleared_seconds REAL")
    if "waiting_peak" not in columns:
        connection.execute("ALTER TABLE stalls ADD COLUMN waiting_peak INTEGER")
    if "working_on" not in columns:
        connection.execute("ALTER TABLE stalls ADD COLUMN working_on TEXT")
    if "outline" not in columns:
        connection.execute("ALTER TABLE stalls ADD COLUMN outline TEXT")


def _bring_answers_up_to_date(connection: sqlite3.Connection) -> None:
    """An older layout's answers given where a stall held them, left
    empty: not known before layout 13 (rule STOR-10)."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(answers)")}
    for name in ("home_held_ms", "answer_held_ms"):
        if name not in columns:
            connection.execute(f"ALTER TABLE answers ADD COLUMN {name} INTEGER")  # nosec B608


def _bring_commands_up_to_date(connection: sqlite3.Connection) -> None:
    """Layout 16's commands given the step that sent each and what Device
    Sentinel said of its device, left empty: not kept before layout 17
    (rules LOOP-19, LOOP-20)."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(commands)")}
    for name in ("step", "device_state"):
        if name not in columns:
            connection.execute(f"ALTER TABLE commands ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")  # nosec B608


def _bring_steps_up_to_date(connection: sqlite3.Connection) -> None:
    """An older layout's budget steps given how the recorder and the
    worker threads were watched: every look, the only way before
    layout 13; and how the stall outline was kept: timed, the only way
    before layout 19 (rule STOR-10)."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(budget_steps)")}
    if "watching" not in columns:
        connection.execute("ALTER TABLE budget_steps ADD COLUMN watching TEXT NOT NULL DEFAULT 'every look'")
    if "outline" not in columns:
        connection.execute("ALTER TABLE budget_steps ADD COLUMN outline TEXT NOT NULL DEFAULT 'timed'")


def _bring_runs_up_to_date(connection: sqlite3.Connection) -> None:
    """An older layout's runs brought up to date, in place. From layout
    2, a run counts as stalled when a stall held it up, since layout 2
    kept no stall the run caused; every older run is an automation's
    (rule STOR-10)."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(automation_runs)")}
    if "late" in columns:
        connection.execute("ALTER TABLE automation_runs RENAME COLUMN late TO stalled")
        connection.execute("ALTER TABLE automation_runs RENAME COLUMN held_up_by TO delayed_by")
        connection.execute("UPDATE automation_runs SET stalled = (delayed_by != '[]')")
    for name, kind in (
        ("delaying", "TEXT NOT NULL DEFAULT '[]'"),
        ("slowest_at_most", "INTEGER NOT NULL DEFAULT 0"),
        ("run_kind", "TEXT NOT NULL DEFAULT 'automation'"),
        ("called_by", "TEXT"),
        ("inside_path", "TEXT"),
        ("inside_kind", "TEXT"),
        ("inside_seconds", "REAL"),
        ("slowest_steps", "TEXT NOT NULL DEFAULT '[]'"),
        ("trigger_at_most", "INTEGER NOT NULL DEFAULT 0"),
        ("trigger_source", "TEXT NOT NULL DEFAULT ''"),
        ("held", "TEXT NOT NULL DEFAULT '[]'"),
    ):
        if name not in columns:
            connection.execute(f"ALTER TABLE automation_runs ADD COLUMN {name} {kind}")  # noqa: S608 - names fixed above


class StallDatabase:
    """The file and the one connection to it."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Name the file; nothing is opened until async_open."""
        self.hass = hass
        self.folder = Path(hass.config.path(FOLDER))
        self.path = self.folder / FILE
        self.last_saved: datetime | None = None
        self.damaged_set_aside = 0
        # Records passed over when the file was opened, for a value of the
        # wrong kind (rule STOR-14).
        self.unreadable_dropped = 0
        # The last time the file was put in order since loaded.
        self.last_optimised: dict[str, Any] | None = None
        self.write_processor_seconds = 0.0
        # Seconds waiting for a worker thread, seconds working there, and
        # the processor time that work used.
        self.timing = [0.0, 0.0, 0.0]
        self.writes = 0
        self._connection: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()
        self._backup_running = False
        self.write_waiting = False

    # ----------------------------------------------- in a worker thread

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        connection.execute("PRAGMA synchronous=NORMAL")
        return connection

    def _open_sync(self) -> None:
        """Open the file, setting aside one that cannot be read or was
        written by a later Latency Sentinel (rules STOR-09, STOR-10)."""
        self.folder.mkdir(parents=True, exist_ok=True)
        try:
            self._connection = self._prepare(self._connect())
        except sqlite3.DatabaseError as error:
            self._set_aside(error)
            self._connection = self._prepare(self._connect())

    def _prepare(self, connection: sqlite3.Connection) -> sqlite3.Connection:
        try:
            if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("the file failed its own check")
            connection.executescript(LAYOUT)
            row = connection.execute("SELECT value FROM meta WHERE key = 'layout'").fetchone()
            if row is not None and not str(row[0]).isdigit():
                raise sqlite3.DatabaseError("the file does not say its own layout")
            if row is None:
                connection.execute("INSERT INTO meta (key, value) VALUES ('layout', ?)", (str(LAYOUT_VERSION),))
            elif int(row[0]) > LAYOUT_VERSION:
                # A newer version's file, kept as it is when it says this
                # one can use it (rule STOR-10).
                readable = connection.execute("SELECT value FROM meta WHERE key = ?", (READABLE_FROM_KEY,)).fetchone()
                if readable is None or not readable[0].isdigit() or int(readable[0]) > LAYOUT_VERSION:
                    raise LayoutTooNew(f"layout {row[0]} is newer than {LAYOUT_VERSION}")
            elif int(row[0]) < LAYOUT_VERSION:
                # The tables an older layout lacked were made above.
                connection.execute("BEGIN")
                _bring_runs_up_to_date(connection)
                _bring_stalls_up_to_date(connection)
                _bring_steps_up_to_date(connection)
                _bring_answers_up_to_date(connection)
                _bring_commands_up_to_date(connection)
                connection.execute("UPDATE meta SET value = ? WHERE key = 'layout'", (str(LAYOUT_VERSION),))
                connection.execute("COMMIT")
            if row is None or int(row[0]) <= LAYOUT_VERSION:
                self._keep_meta(connection, READABLE_FROM_KEY, str(READABLE_FROM_LAYOUT))
            self.unreadable_dropped = _drop_unreadable(connection)
            saved = connection.execute("SELECT value FROM meta WHERE key = 'last_saved_utc'").fetchone()
            self.last_saved = datetime.fromisoformat(saved[0]) if saved else None
        except Exception:
            connection.close()
            raise
        return connection

    @staticmethod
    def _keep_meta(connection: sqlite3.Connection, key: str, value: str) -> None:
        connection.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def _optimise_sync(self, today: date) -> dict[str, Any] | None:
        """Put the file in order when a week has passed (rule STOR-13).
        Space freed by old records is used again by new ones, so a file is
        rewritten only when a busy spell has left much of it empty."""
        connection = self._open_connection()
        row = connection.execute("SELECT value FROM meta WHERE key = ?", (OPTIMISED_KEY,)).fetchone()
        with contextlib.suppress(ValueError):
            if row is not None and 0 <= (today - date.fromisoformat(row[0])).days < OPTIMISE_EVERY_DAYS:
                return None
        started, processor = time.monotonic(), time.thread_time()
        before = self.path.stat().st_size
        pages = connection.execute("PRAGMA page_count").fetchone()[0]
        empty = connection.execute("PRAGMA freelist_count").fetchone()[0] / max(pages, 1)
        connection.execute("PRAGMA optimize")
        rewritten = empty >= OPTIMISE_EMPTY_SHARE and shutil.disk_usage(self.folder).free > 2 * before
        if rewritten:
            connection.execute("VACUUM")
        self._keep_meta(connection, OPTIMISED_KEY, today.isoformat())
        self.write_processor_seconds += time.thread_time() - processor
        return {
            "on": today.isoformat(), "empty_percent": round(empty * 100, 1), "rewritten": rewritten,
            "bytes_before": before, "bytes_after": self.path.stat().st_size,
            "seconds": round(time.monotonic() - started, 3),
        }

    def _set_aside(self, error: Exception) -> None:
        stamp = dt_util.utcnow().strftime("%Y%m%dT%H%M%SZ")
        aside = self.folder / f"{DAMAGED_PREFIX}{stamp}"
        self.path.replace(aside)
        for extra in (self.folder / f"{FILE}-journal",):
            with contextlib.suppress(FileNotFoundError):
                extra.unlink()
        self.damaged_set_aside += 1
        LOGGER.warning("The database could not be read (%s); it was set aside as %s and a new one started", error, aside.name)

    @property
    def is_open(self) -> bool:
        """Whether the file is open."""
        return self._connection is not None

    def _open_connection(self) -> sqlite3.Connection:
        if self._connection is None:
            raise sqlite3.ProgrammingError("the database is not open")
        return self._connection

    def _load_day_sync(self, local_date: str) -> tuple[DayRecord | None, list[StoredStall]]:
        """Read one day back: its record, its totals and its stalls
        (rule STOR-08)."""
        connection = self._open_connection()
        row = connection.execute(
            "SELECT checks, lateness, processor_seconds FROM days WHERE local_date = ?", (local_date,)
        ).fetchone()
        totals = connection.execute(
            "SELECT COALESCE(SUM(stalls), 0), COALESCE(SUM(start_up_stalls), 0), COALESCE(MAX(worst_seconds), 0)"
            " FROM daily_totals WHERE local_date = ?",
            (local_date,),
        ).fetchone()
        day = None
        if row is not None or totals[0] or totals[1]:
            checks, lateness, processor = row if row is not None else (0, "[]", 0.0)
            ranges = json.loads(lateness)
            if not all(isinstance(number, int) for number in ranges):
                ranges = []
            day = DayRecord(local_date, checks, ranges, processor, totals[0], totals[1], totals[2])
        # Only the stalls held in memory are read back: the day's counts
        # come from its totals, and a busy house can keep tens of
        # thousands of stalls a day, which took a Raspberry Pi 4 most of
        # 17 seconds to read and turn back into stalls (rule STOR-08).
        stalls = self._load_stalls_sync(local_date, newest=STALLS_HELD_PER_DAY)
        if not any(not stall.during_start_up for stall in stalls):
            # The last stall the sensor shows is never one from start-up;
            # when every stall held is one, the newest other is read alone.
            stalls = self._newest_after_start_up_sync(local_date) + stalls
        return day, stalls

    _STALL_COLUMNS = (
        "SELECT local_date, ended_utc, seconds, during_start_up, seen_by, integration, library,"
        " where_lines, snapshots, look_seconds, cleared_seconds, waiting_peak, working_on, outline FROM stalls"
    )

    @staticmethod
    def _stall_from_row(r: Any) -> StoredStall:
        outline, mode = _outline_from(r[13])
        return StoredStall(
            r[0], r[1], r[2], bool(r[3]), r[4], r[5], r[6], _strings(r[7]), r[8], r[9], r[10], r[11], r[12],
            outline=outline, outline_mode=mode,
        )

    def _load_stalls_sync(self, local_date: str, newest: int | None = None) -> list[StoredStall]:
        """Read one day's stalls back, oldest first, or only its `newest`
        (rule STOR-08)."""
        connection = self._open_connection()
        if newest is None:
            every = connection.execute(f"{self._STALL_COLUMNS} WHERE local_date = ? ORDER BY id", (local_date,))
            return [self._stall_from_row(r) for r in every]
        latest = connection.execute(
            f"{self._STALL_COLUMNS} WHERE local_date = ? ORDER BY id DESC LIMIT ?", (local_date, newest)
        ).fetchall()
        return [self._stall_from_row(r) for r in reversed(latest)]

    def _newest_after_start_up_sync(self, local_date: str) -> list[StoredStall]:
        """The day's newest stall that did not come during start-up, if any."""
        row = self._open_connection().execute(
            f"{self._STALL_COLUMNS} WHERE local_date = ? AND during_start_up = 0 ORDER BY id DESC LIMIT 1",
            (local_date,),
        ).fetchone()
        return [self._stall_from_row(row)] if row is not None else []

    def _load_budget_steps_sync(self, local_date: str) -> list[BudgetStep]:
        """Read one day's budget steps back, oldest first (rule BUD-07)."""
        connection = self._open_connection()
        return [
            BudgetStep(datetime.fromisoformat(r[0]), r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8])
            for r in connection.execute(
                "SELECT at_utc, happened, level, look_seconds, automation_timing, seconds_per_hour,"
                " budget_used_percent, watching, outline FROM budget_steps WHERE local_date = ? ORDER BY id",
                (local_date,),
            )
        ]

    def _write_sync(self, batch: Batch, today: date, saved: datetime) -> float:
        """Write one batch in one transaction, trim old records, and
        return the processor time it took (rules STOR-05, STOR-06)."""
        started = time.thread_time()
        connection = self._open_connection()
        connection.execute("BEGIN")
        try:
            for stall in batch.stalls:
                connection.execute(
                    "INSERT INTO stalls (local_date, ended_utc, seconds, during_start_up, seen_by, integration,"
                    " library, where_lines, snapshots, look_seconds, cleared_seconds, waiting_peak, working_on,"
                    " outline) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        stall.local_date, stall.ended_utc, stall.seconds, int(stall.during_start_up),
                        stall.seen_by, stall.integration, stall.library, json.dumps(stall.where), stall.snapshots,
                        stall.look_seconds, stall.cleared_seconds, stall.waiting_peak, stall.working_on,
                        json.dumps({"mode": stall.outline_mode or "timed", "steps": stall.outline})
                        if stall.outline else None,
                    ),
                )
                connection.execute(
                    "INSERT INTO daily_totals (local_date, integration, stalls, start_up_stalls, worst_seconds,"
                    " total_seconds) VALUES (?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT (local_date, integration) DO UPDATE SET"
                    " stalls = stalls + excluded.stalls,"
                    " start_up_stalls = start_up_stalls + excluded.start_up_stalls,"
                    " worst_seconds = MAX(worst_seconds, excluded.worst_seconds),"
                    " total_seconds = total_seconds + excluded.total_seconds",
                    (
                        stall.local_date, stall.integration or "unknown",
                        0 if stall.during_start_up else 1, 1 if stall.during_start_up else 0,
                        0.0 if stall.during_start_up else stall.seconds, stall.seconds,
                    ),
                )
            for run in batch.runs:
                slowest = run.slowest
                inside = slowest.inside if slowest else None
                connection.execute(
                    "INSERT INTO automation_runs (local_date, entity_id, name, started_utc, own_seconds,"
                    " normal_seconds, stalled, trigger_seconds, conditions_seconds, actions_seconds,"
                    " waiting_seconds, slowest_path, slowest_kind, slowest_seconds, delayed_by, delaying,"
                    " slowest_at_most, run_kind, called_by, inside_path, inside_kind, inside_seconds, slowest_steps,"
                    " trigger_at_most, trigger_source, held)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        run.local_date, run.entity_id, run.name, run.started.isoformat(), run.own_seconds,
                        run.normal_seconds, int(run.stalled), run.trigger_seconds, run.conditions_seconds,
                        run.actions_seconds, run.waiting_seconds,
                        slowest.path if slowest else None, slowest.kind if slowest else None,
                        slowest.seconds if slowest else None, json.dumps(run.delayed_by), json.dumps(run.delaying),
                        int(slowest.at_most) if slowest else 0, run.kind, run.called_by,
                        inside.path if inside else None, inside.kind if inside else None,
                        inside.seconds if inside else None,
                        json.dumps([_step_row(step) for step in run.slowest_steps]),
                        int(run.trigger_at_most), run.trigger, json.dumps(run.held),
                    ),
                )
            for step in batch.steps:
                connection.execute(
                    "INSERT INTO budget_steps (local_date, at_utc, happened, level, look_seconds,"
                    " automation_timing, seconds_per_hour, budget_used_percent, watching, outline)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        step.local_date, step.at.isoformat(), step.happened, step.level, step.look_seconds,
                        step.automations, step.seconds_per_hour, step.used_percent, step.watching, step.outline,
                    ),
                )
            for happening in batch.happenings:
                connection.execute(
                    "INSERT INTO events (local_date, at_utc, kind, subject, detail) VALUES (?, ?, ?, ?, ?)",
                    (happening.local_date, happening.at.isoformat(), happening.kind, happening.subject,
                     happening.detail),
                )
            for updates in batch.update_days:
                connection.execute(
                    "INSERT INTO update_days (local_date, integration, updates, failures, slow, longest_seconds,"
                    " total_seconds, usual_seconds) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT (local_date, integration) DO UPDATE SET updates = excluded.updates,"
                    " failures = excluded.failures, slow = excluded.slow,"
                    " longest_seconds = excluded.longest_seconds, total_seconds = excluded.total_seconds,"
                    " usual_seconds = excluded.usual_seconds",
                    (
                        updates.local_date, updates.integration, updates.updates, updates.failures, updates.slow,
                        updates.longest_seconds, updates.total_seconds, updates.usual_seconds,
                    ),
                )
            for answer in batch.answers:
                connection.execute(
                    "INSERT INTO answers (local_date, sent_utc, entity_id, device_id, integration, service, outcome,"
                    " sent_by, home_ms, device_ms, usual_ms, waited_ms, held_ms, held_by, from_set_message,"
                    " upstream_down, late, told, home_held_ms, answer_held_ms)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        answer.local_date, answer.sent_utc, answer.entity_id, answer.device_id, answer.integration,
                        answer.service, answer.outcome, answer.who, answer.home_ms, answer.device_ms,
                        answer.usual_ms, answer.waited_ms, answer.held_ms, answer.held_by,
                        int(answer.from_set_message), answer.upstream_down, int(answer.late), int(answer.told),
                        answer.home_held_ms, answer.answer_held_ms,
                    ),
                )
            for command in batch.commands:
                connection.execute(
                    "INSERT INTO commands (local_date, sent_utc, entity_id, device_id, integration, service,"
                    " sent_by, total_ms, turn_ms, running_ms, held_ms, held_by, failed, step, device_state)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        command.local_date, command.sent_utc, command.entity_id, command.device_id,
                        command.integration, command.service, command.who, command.total_ms, command.turn_ms,
                        command.running_ms, command.held_ms, command.held_by, int(command.failed),
                        command.step, command.device_state,
                    ),
                )
            for named, local_date, sent_utc, entity_id in batch.command_steps:
                connection.execute(
                    "UPDATE commands SET step = ? WHERE local_date = ? AND sent_utc = ? AND entity_id = ? AND step = ''",
                    (named, local_date, sent_utc, entity_id),
                )
            for answers in batch.answer_days:
                connection.execute(
                    "INSERT INTO answer_days (local_date, integration, events, paired, confirmed, no_response,"
                    " failed, superseded, touched, touched_under_half_second, touched_half_to_one_second,"
                    " touched_one_second_or_more, told, device_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT (local_date, integration) DO UPDATE SET events = excluded.events,"
                    " paired = excluded.paired, confirmed = excluded.confirmed,"
                    " no_response = excluded.no_response, failed = excluded.failed,"
                    " superseded = excluded.superseded, touched = excluded.touched,"
                    " touched_under_half_second = excluded.touched_under_half_second,"
                    " touched_half_to_one_second = excluded.touched_half_to_one_second,"
                    " touched_one_second_or_more = excluded.touched_one_second_or_more,"
                    " told = excluded.told, device_ms = excluded.device_ms",
                    (
                        answers.local_date, answers.integration, answers.events, answers.paired, answers.confirmed,
                        answers.no_response, answers.failed, answers.superseded, answers.touched_by_stall,
                        answers.touched_under_half_second, answers.touched_half_to_one_second,
                        answers.touched_one_second_or_more, answers.told, json.dumps(answers.device_ms),
                    ),
                )
            for day in batch.days:
                connection.execute(
                    "INSERT INTO days (local_date, checks, lateness, processor_seconds) VALUES (?, ?, ?, ?)"
                    " ON CONFLICT (local_date) DO UPDATE SET checks = excluded.checks,"
                    " lateness = excluded.lateness, processor_seconds = excluded.processor_seconds",
                    (day.local_date, day.checks, json.dumps(day.lateness), day.processor_seconds),
                )
            stalls_from = (today - timedelta(days=STALLS_KEPT_DAYS - 1)).isoformat()
            days_from = (today - timedelta(days=DAYS_KEPT - 1)).isoformat()
            connection.execute("DELETE FROM stalls WHERE local_date < ?", (stalls_from,))
            connection.execute("DELETE FROM automation_runs WHERE local_date < ?", (stalls_from,))
            connection.execute("DELETE FROM budget_steps WHERE local_date < ?", (stalls_from,))
            connection.execute("DELETE FROM events WHERE local_date < ?", (stalls_from,))
            connection.execute("DELETE FROM daily_totals WHERE local_date < ?", (days_from,))
            connection.execute("DELETE FROM days WHERE local_date < ?", (days_from,))
            connection.execute("DELETE FROM update_days WHERE local_date < ?", (days_from,))
            connection.execute("DELETE FROM answers WHERE local_date < ?", (stalls_from,))
            connection.execute("DELETE FROM commands WHERE local_date < ?", (stalls_from,))
            connection.execute("DELETE FROM answer_days WHERE local_date < ?", (days_from,))
            if batch.device_states is not None:
                connection.execute(
                    "INSERT INTO meta (key, value) VALUES ('device_states', ?)"
                    " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                    (batch.device_states,),
                )
            # The time of this write, kept in the file so it survives a
            # restart or a power cut (rule STOR-12).
            connection.execute(
                "INSERT INTO meta (key, value) VALUES ('last_saved_utc', ?)"
                " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (saved.isoformat(),),
            )
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
        return time.thread_time() - started

    def _load_automations_sync(self, local_date: str) -> tuple[dict[str, list[float]], list[AutomationRun]]:
        """Read back each automation's recent runs, for its normal, and
        today's runs (rule AUTO-06)."""
        connection = self._open_connection()
        normals: dict[str, list[float]] = {}
        # Each automation's newest runs, found by its index: reading every
        # run kept grew with the file, to half a second at a quarter of a
        # million runs (rule AUTO-06).
        for (entity_id,) in connection.execute("SELECT DISTINCT entity_id FROM automation_runs").fetchall():
            newest = connection.execute(
                "SELECT own_seconds FROM automation_runs WHERE entity_id = ? ORDER BY id DESC LIMIT ?",
                (entity_id, RUNS_FOR_NORMAL),
            ).fetchall()
            normals[entity_id] = [seconds for (seconds,) in reversed(newest)]
        today = [
            _run_from_row(r)
            for r in connection.execute(
                "SELECT entity_id, name, started_utc, trigger_seconds, conditions_seconds, actions_seconds,"
                " waiting_seconds, own_seconds, slowest_path, slowest_kind, slowest_seconds, normal_seconds,"
                " delayed_by, delaying, slowest_at_most, run_kind, called_by, inside_path, inside_kind,"
                " inside_seconds, slowest_steps, trigger_at_most, trigger_source, held FROM automation_runs WHERE local_date = ? ORDER BY id",
                (local_date,),
            )
        ]
        return normals, today

    def _summary_sync(self) -> dict[str, Any]:
        connection = self._connection
        size = self.path.stat().st_size if self.path.exists() else 0
        if connection is None:
            return {"bytes": size}
        optimised = connection.execute("SELECT value FROM meta WHERE key = ?", (OPTIMISED_KEY,)).fetchone()
        return {
            "bytes": size,
            "put_in_order_on": optimised[0] if optimised else None,
            "stalls_kept": connection.execute("SELECT COUNT(*) FROM stalls").fetchone()[0],
            "days_kept": connection.execute("SELECT COUNT(*) FROM days").fetchone()[0],
            "automation_runs_kept": connection.execute("SELECT COUNT(*) FROM automation_runs").fetchone()[0],
            "budget_steps_kept": connection.execute("SELECT COUNT(*) FROM budget_steps").fetchone()[0],
            "events_kept": connection.execute("SELECT COUNT(*) FROM events").fetchone()[0],
            "update_days_kept": connection.execute("SELECT COUNT(*) FROM update_days").fetchone()[0],
            "answers_kept": connection.execute("SELECT COUNT(*) FROM answers").fetchone()[0],
            "answer_days_kept": connection.execute("SELECT COUNT(*) FROM answer_days").fetchone()[0],
            "commands_kept": connection.execute("SELECT COUNT(*) FROM commands").fetchone()[0],
        }

    def _close_sync(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    # --------------------------------------------------- on the loop

    def _job(self, work: Callable[..., T], *args: Any) -> Awaitable[T]:
        """Run work on a worker thread, timing apart how long it waited for
        a free worker and how long it took (rule LOOP-08)."""
        handed = time.perf_counter()

        def timed() -> T:
            began = time.perf_counter()
            used = time.thread_time()
            try:
                return work(*args)
            finally:
                self.timing[0] += began - handed
                self.timing[1] += time.perf_counter() - began
                # The processor time the work used, apart from the time
                # it waited for Python or the disk (rule LOOP-08).
                self.timing[2] += time.thread_time() - used

        return self.hass.async_add_executor_job(timed)

    async def async_open(self) -> None:
        """Open the file in a worker thread."""
        async with self._lock:
            await self._job(self._open_sync)

    async def async_load_day(self, local_date: date) -> tuple[DayRecord | None, list[StoredStall]]:
        """Read one day back in a worker thread."""
        async with self._lock:
            return await self._job(self._load_day_sync, local_date.isoformat())

    async def async_load_update_days(self, local_date: date) -> list[UpdateDay]:
        """One day's updates for each integration, read back in a worker
        thread (rules LOOP-15, STOR-08)."""
        async with self._lock:
            return await self._job(self._load_update_days_sync, local_date.isoformat())

    def _load_update_days_sync(self, local_date: str) -> list[UpdateDay]:
        if self._connection is None:
            return []
        rows = self._connection.execute(
            "SELECT local_date, integration, updates, failures, slow, longest_seconds, total_seconds, usual_seconds"
            " FROM update_days WHERE local_date = ?",
            (local_date,),
        ).fetchall()
        return [update_day_from_row(row) for row in rows]

    async def async_announcement_counts(
        self, local_date: date, chosen: dict[str, Any], learned: dict[str, dict[str, normals.Normal]] | None = None
    ) -> dict[str, Any]:
        """How often each kind would have fired on `local_date` at the
        thresholds chosen, counted in a worker thread (rules NOTE-03,
        NOTE-04)."""
        async with self._lock:
            return await self._job(self._announcement_counts_sync, local_date.isoformat(), chosen, learned)

    def _announcement_counts_sync(
        self, day: str, chosen: dict[str, Any], learned: dict[str, dict[str, normals.Normal]] | None
    ) -> dict[str, Any]:
        if self._connection is None:
            return {}
        return announcements.counts_sync(self._connection, day, chosen, learned)

    async def async_normals(
        self, local_date: date, curves: dict[str, tuple[tuple[float, float], tuple[float, float]]] | None = None
    ) -> dict[str, dict[str, normals.Normal]]:
        """Each device's and automation's normal from `local_date`, or
        from the seven days to it where that day had few times, worked
        out in a worker thread after midnight (rule NOTE-04). `curves`
        holds each kind's deltas and reference times (rule CFG-08)."""
        async with self._lock:
            return await self._job(self._normals_sync, local_date, curves or {})

    def _normals_sync(
        self, local_date: date, curves: dict[str, tuple[tuple[float, float], tuple[float, float]]]
    ) -> dict[str, dict[str, normals.Normal]]:
        if self._connection is None:
            return {}
        day = local_date.isoformat()
        first = (local_date - timedelta(days=normals.DAYS_WHEN_FEW - 1)).isoformat()
        found: dict[str, dict[str, normals.Normal]] = {}
        for kind, sql in (
            ("device_latency", "SELECT local_date, entity_id, device_ms / 1000.0, late FROM answers"
             " WHERE local_date BETWEEN ? AND ? AND device_ms > 0"),
            ("combined_latency", "SELECT local_date, entity_id, (home_ms + device_ms) / 1000.0, late FROM answers"
             " WHERE local_date BETWEEN ? AND ? AND device_ms > 0"),
            ("automations_delayed", "SELECT local_date, entity_id, own_seconds, 0 FROM automation_runs"
             " WHERE local_date BETWEEN ? AND ? AND own_seconds > 0"),
        ):
            yesterday: dict[str, list[tuple[float, bool]]] = {}
            week: dict[str, list[tuple[float, bool]]] = {}
            for at, key, seconds, late in self._connection.execute(sql, (first, day)):
                week.setdefault(key, []).append((seconds, bool(late)))
                if at == day:
                    yesterday.setdefault(key, []).append((seconds, bool(late)))
            deltas, references = curves.get(kind, (normals.DEFAULT_DELTAS, normals.DEFAULT_REFERENCES))
            found[kind] = normals.fit_all(
                {key: normals.without_presses(times) for key, times in yesterday.items()},
                {key: normals.without_presses(times) for key, times in week.items()},
                deltas, references,
            )
        return found

    async def async_load_answer_days(self, local_date: date) -> list[ResponseDay]:
        """One day's answers from Device Sentinel for each integration,
        read back in a worker thread (rules LOOP-17, STOR-08)."""
        async with self._lock:
            day = local_date.isoformat()
            return await self._job(self._load_answer_days_sync, day, day)

    async def async_load_answer_days_between(self, first: date, last: date) -> list[ResponseDay]:
        """Each integration's answers for each day from `first` to `last`,
        read in a worker thread for the Devices view (rule DASH-20)."""
        async with self._lock:
            return await self._job(
                self._load_answer_days_sync, first.isoformat(), last.isoformat()
            )

    def _load_answer_days_sync(self, first: str, last: str) -> list[ResponseDay]:
        if self._connection is None:
            return []
        rows = self._connection.execute(
            "SELECT local_date, integration, events, paired, confirmed, no_response, failed, superseded, touched,"
            " touched_under_half_second, touched_half_to_one_second, touched_one_second_or_more, told, device_ms"
            " FROM answer_days WHERE local_date BETWEEN ? AND ? ORDER BY local_date",
            (first, last),
        ).fetchall()
        found = []
        for row in rows:
            try:
                times = json.loads(row[13])
            except ValueError:
                times = []
            found.append(
                ResponseDay(
                    local_date=row[0], integration=row[1], events=row[2], paired=row[3], confirmed=row[4],
                    no_response=row[5], failed=row[6], superseded=row[7], touched_by_stall=row[8],
                    touched_under_half_second=row[9], touched_half_to_one_second=row[10],
                    touched_one_second_or_more=row[11], told=row[12],
                    device_ms=[t for t in times if isinstance(t, int)] if isinstance(times, list) else [],
                )
            )
        return found

    async def async_load_period(self, since: datetime, until: datetime) -> PeriodRecord:
        """Read what fell from `since` to `until` in a worker thread, for
        the dashboard (rule DASH-02). The page needs no stall's stack, so
        none is read."""
        async with self._lock:
            return await self._job(self._load_period_sync, since, until)

    def _load_period_sync(self, since: datetime, until: datetime) -> PeriodRecord:
        connection = self._open_connection()
        first = dt_util.as_local(since).date().isoformat()
        last = dt_util.as_local(until).date().isoformat()

        def inside(at: str) -> bool:
            return since <= datetime.fromisoformat(at) <= until

        # Each stall's outline is read too, for where each cause's time
        # went (rule DASH-13).
        stalls = [
            StoredStall(r[0], r[1], r[2], bool(r[3]), r[4], r[5], r[6], [], r[7], r[8], r[9], r[10], r[12], r[11],
                        *_outline_from(r[13]))
            for r in connection.execute(
                "SELECT local_date, ended_utc, seconds, during_start_up, seen_by, integration, library,"
                " snapshots, look_seconds, cleared_seconds, waiting_peak, where_lines, working_on, outline FROM stalls"
                " WHERE local_date BETWEEN ? AND ? ORDER BY id",
                (first, last),
            )
            if inside(r[1])
        ]
        runs = []
        for name, started, trigger, conditions, actions, delayed_by, delaying, entity_id, source, held in (
            connection.execute(
            "SELECT name, started_utc, trigger_seconds, conditions_seconds, actions_seconds, delayed_by, delaying,"
            " entity_id, trigger_source, held"
            " FROM automation_runs WHERE local_date BETWEEN ? AND ? AND stalled = 1 AND called_by IS NULL"
            " ORDER BY id",
            (first, last),
        )):
            # A day ends at midnight, which is the next day's date too.
            if not inside(started):
                continue
            runs.append(run_span(name, datetime.fromisoformat(started), trigger, conditions, actions,
                                 [*_strings(delayed_by), *_strings(delaying)], entity_id, source, _held(held)))
        happenings = [
            happening
            for happening in happenings_from_rows(
                connection.execute(
                    "SELECT at_utc, kind, subject, detail FROM events WHERE local_date BETWEEN ? AND ? ORDER BY id",
                    (first, last),
                ).fetchall()
            )
            if since <= happening.at <= until
        ]
        paused = any(
            inside(at)
            for (at,) in connection.execute(
                "SELECT at_utc FROM budget_steps WHERE local_date BETWEEN ? AND ? AND automation_timing = ?",
                (first, last, AUTOMATIONS_PAUSED),
            )
        )
        return PeriodRecord(stalls, runs, happenings, paused)

    async def async_with_answers(
        self, since: datetime, until: datetime, more: list[Answer], use: Callable[[list[Answer]], T]
    ) -> T:
        """Every answer to a command sent from `since` to `until`, oldest
        first, with `more` after them, handed to `use` in a worker thread;
        only what `use` makes comes back (rule DASH-20)."""
        async with self._lock:
            return await self._job(
                lambda: use([*self._load_answers_sync(since, until), *more])
            )

    def _load_answers_sync(self, since: datetime, until: datetime) -> list[Answer]:
        connection = self._open_connection()
        first = dt_util.as_local(since).date().isoformat()
        last = dt_util.as_local(until).date().isoformat()
        low, high = dt_util.as_utc(since), dt_util.as_utc(until)
        found = []
        for r in connection.execute(
            "SELECT local_date, sent_utc, entity_id, device_id, integration, service, outcome, sent_by, home_ms,"
            " device_ms, usual_ms, waited_ms, held_ms, held_by, from_set_message, upstream_down, late, told,"
            " home_held_ms, answer_held_ms FROM answers WHERE local_date BETWEEN ? AND ? ORDER BY id",
            (first, last),
        ):
            answer = Answer(
                r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10], r[11], r[12], r[13],
                bool(r[14]), r[15], bool(r[16]), bool(r[17]), r[18], r[19],
            )
            if low <= datetime.fromisoformat(answer.sent_utc) <= high:
                found.append(answer)
        return found

    async def async_with_commands(
        self, since: datetime, until: datetime, commands: list[KeptCommand], answers: list[Answer],
        use: Callable[[list[KeptCommand], list[Answer]], T],
    ) -> T:
        """Every command sent from `since` to `until` and every answer to
        one, oldest first, with those not yet written after them, handed to
        `use` in a worker thread; only what `use` makes comes back (rules
        LOOP-19, DASH-20)."""
        async with self._lock:
            return await self._job(
                lambda: use(
                    [*self._load_commands_sync(since, until), *commands],
                    [*self._load_answers_sync(since, until), *answers],
                )
            )

    def _load_commands_sync(self, since: datetime, until: datetime) -> list[KeptCommand]:
        connection = self._open_connection()
        first = dt_util.as_local(since).date().isoformat()
        last = dt_util.as_local(until).date().isoformat()
        low, high = dt_util.as_utc(since), dt_util.as_utc(until)
        found = []
        for r in connection.execute(
            "SELECT local_date, sent_utc, entity_id, device_id, integration, service, sent_by, total_ms, turn_ms,"
            " running_ms, held_ms, held_by, failed, step, device_state FROM commands"
            " WHERE local_date BETWEEN ? AND ? ORDER BY id",
            (first, last),
        ):
            command = KeptCommand(
                r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10], r[11], bool(r[12]), r[13], r[14]
            )
            if low <= datetime.fromisoformat(command.sent_utc) <= high:
                found.append(command)
        return found

    async def async_load_device_states(self) -> str | None:
        """What Device Sentinel last said of each device, as kept at the
        last write (rule LOOP-20)."""
        async with self._lock:
            return await self._job(self._load_meta_sync, "device_states")

    def _load_meta_sync(self, key: str) -> str | None:
        row = self._open_connection().execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return str(row[0]) if row else None

    async def async_command_steps(self, wanted: list[tuple[str, str, str, str]]) -> list[str]:
        """The step that sent each command asked for, by its entity, who
        sent it and when it was sent (between two times), or empty (rule
        LOOP-19)."""
        async with self._lock:
            return await self._job(self._command_steps_sync, wanted)

    def _command_steps_sync(self, wanted: list[tuple[str, str, str, str]]) -> list[str]:
        connection = self._open_connection()
        found = []
        for entity_id, who, low, high in wanted:
            row = connection.execute(
                "SELECT step FROM commands WHERE entity_id = ? AND sent_by = ? AND sent_utc BETWEEN ? AND ?"
                " AND step != '' ORDER BY id LIMIT 1",
                (entity_id, who, low, high),
            ).fetchone()
            found.append(str(row[0]) if row else "")
        return found

    async def async_load_command_days(self, local_date: date) -> dict[str, CommandDay]:
        """Each integration's commands on one day, from the commands kept,
        for today's counts after a restart (rules LOOP-19, STOR-08)."""
        async with self._lock:
            return await self._job(self._load_command_days_sync, local_date.isoformat())

    def _load_command_days_sync(self, local_date: str) -> dict[str, CommandDay]:
        connection = self._open_connection()
        return {
            integration: CommandDay(commands, held, longest / 1000)
            for integration, commands, held, longest in connection.execute(
                "SELECT integration, COUNT(*), SUM(turn_ms + running_ms + held_ms >= ?), MAX(total_ms)"
                " FROM commands WHERE local_date = ? GROUP BY integration",
                (round(HELD_SECONDS * 1000), local_date),
            )
        }

    async def async_with_runs(
        self, since: datetime, until: datetime, more: list[AutomationRun], use: Callable[[list[AutomationRun]], T]
    ) -> T:
        """Every run of an automation or script that started from `since`
        to `until`, not one called by another, oldest first, with `more`
        after them, handed to `use` in a worker thread; only what `use`
        makes comes back (rule DASH-17)."""
        async with self._lock:
            return await self._job(
                lambda: use([*self._load_runs_sync(since, until), *more])
            )

    def _load_runs_sync(self, since: datetime, until: datetime) -> list[AutomationRun]:
        connection = self._open_connection()
        first = dt_util.as_local(since).date().isoformat()
        last = dt_util.as_local(until).date().isoformat()
        runs = [
            _run_from_row(r)
            for r in connection.execute(
                "SELECT entity_id, name, started_utc, trigger_seconds, conditions_seconds, actions_seconds,"
                " waiting_seconds, own_seconds, slowest_path, slowest_kind, slowest_seconds, normal_seconds,"
                " delayed_by, delaying, slowest_at_most, run_kind, called_by, inside_path, inside_kind,"
                " inside_seconds, slowest_steps, trigger_at_most, trigger_source, held FROM automation_runs"
                " WHERE local_date BETWEEN ? AND ? ORDER BY id",
                (first, last),
            )
        ]
        return [run for run in runs if since <= run.started <= until]

    async def async_load_steps(self, since: datetime, until: datetime) -> list[BudgetStep]:
        """The budget's steps from `since` to `until`, oldest first (rule DASH-18)."""
        async with self._lock:
            return await self._job(self._load_steps_sync, since, until)

    def _load_steps_sync(self, since: datetime, until: datetime) -> list[BudgetStep]:
        connection = self._open_connection()
        first = dt_util.as_local(since).date().isoformat()
        last = dt_util.as_local(until).date().isoformat()
        steps = [
            BudgetStep(datetime.fromisoformat(r[0]), r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8])
            for r in connection.execute(
                "SELECT at_utc, happened, level, look_seconds, automation_timing, seconds_per_hour,"
                " budget_used_percent, watching, outline FROM budget_steps WHERE local_date BETWEEN ? AND ? ORDER BY id",
                (first, last),
            )
        ]
        return [step for step in steps if since <= step.at <= until]

    async def async_find_stall(self, ended: datetime) -> StoredStall | None:
        """The stall that ended at a moment, with where Home Assistant was
        held, read in a worker thread (rule DASH-18)."""
        async with self._lock:
            return await self._job(self._find_stall_sync, ended)

    def _find_stall_sync(self, ended: datetime) -> StoredStall | None:
        def apart(stall: StoredStall) -> float:
            return abs((datetime.fromisoformat(stall.ended_utc) - ended).total_seconds())

        # SQLite picks out the stalls that ended near the moment, so only
        # those are read and decoded, not the whole day (rule DASH-18).
        rows = self._open_connection().execute(
            f"{self._STALL_COLUMNS} WHERE local_date = ?"
            " AND ABS(julianday(ended_utc) - julianday(?)) * 86400.0 < ?",
            (dt_util.as_local(ended).date().isoformat(), ended.isoformat(), SAME_STALL_SECONDS * 2),
        ).fetchall()
        closest = min((self._stall_from_row(r) for r in rows), key=apart, default=None)
        return closest if closest is not None and apart(closest) < SAME_STALL_SECONDS else None

    async def async_load_versions(self) -> dict[str, str] | None:
        """The versions seen at the last start, or None at the first
        (rule EVT-02)."""
        async with self._lock:
            return await self._job(self._load_versions_sync)

    def _load_versions_sync(self) -> dict[str, str] | None:
        row = self._open_connection().execute("SELECT value FROM meta WHERE key = 'versions'").fetchone()
        return json.loads(row[0]) if row else None

    async def async_save_versions(self, versions: dict[str, str]) -> None:
        """Keep the versions seen at this start."""
        async with self._lock:
            await self._job(self._save_versions_sync, versions)

    def _save_versions_sync(self, versions: dict[str, str]) -> None:
        self._open_connection().execute(
            "INSERT INTO meta (key, value) VALUES ('versions', ?)"
            " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (json.dumps(versions, sort_keys=True),),
        )

    def _last_budget_step_sync(self) -> BudgetStep | None:
        """The last budget step recorded on any day kept (rule BUD-06)."""
        connection = self._open_connection()
        row = connection.execute(
            "SELECT at_utc, happened, level, look_seconds, automation_timing, seconds_per_hour,"
            " budget_used_percent, watching, outline FROM budget_steps ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return BudgetStep(datetime.fromisoformat(row[0]), row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8]) if row else None

    async def async_last_budget_step(self) -> BudgetStep | None:
        """Read the last budget step recorded in a worker thread
        (rule BUD-06)."""
        if self._connection is None:
            return None
        async with self._lock:
            return await self._job(self._last_budget_step_sync)

    async def async_load_budget_steps(self, local_date: date) -> list[BudgetStep]:
        """Read back the day's budget steps in a worker thread
        (rule BUD-07)."""
        async with self._lock:
            return await self._job(self._load_budget_steps_sync, local_date.isoformat())

    async def async_load_automations(self, local_date: date) -> tuple[dict[str, list[float]], list[AutomationRun]]:
        """Read back the automations' normals and today's runs in a worker
        thread."""
        async with self._lock:
            return await self._job(self._load_automations_sync, local_date.isoformat())

    async def async_write(self, batch: Batch) -> bool:
        """Write a batch, unless a backup is running: then say so and
        leave it for later (rule STOR-07)."""
        async with self._lock:
            if self._backup_running or self._connection is None:
                self.write_waiting = True
                return False
            today = dt_util.now().date()
            saved = dt_util.utcnow()
            spent = await self._job(self._write_sync, batch, today, saved)
            self.write_processor_seconds += spent
            self.writes += 1
            self.last_saved = saved
            self.write_waiting = False
            return True

    async def async_optimise_if_due(self) -> None:
        """Put the file in order once a week, in a worker thread; never
        during a backup, when it waits for the next night (rule STOR-13)."""
        async with self._lock:
            if self._backup_running or self._connection is None:
                return
            try:
                done = await self._job(self._optimise_sync, dt_util.now().date())
            except (sqlite3.Error, OSError) as error:
                # A full disk or a busy file: the records are untouched.
                LOGGER.debug("The database could not be put in order: %s", error)
                return
            if done is not None:
                self.last_optimised = done

    async def async_summary(self) -> dict[str, Any]:
        """The file's size and contents, for the diagnostics."""
        async with self._lock:
            summary = await self._job(self._summary_sync)
        return {
            "path": f"/config/{FOLDER}/{FILE}",
            **summary,
            "layout_version": LAYOUT_VERSION,
            "last_saved_utc": self.last_saved.isoformat() if self.last_saved else None,
            "writes_since_loaded": self.writes,
            "damaged_files_set_aside": self.damaged_set_aside,
            "unreadable_records_dropped": self.unreadable_dropped,
            "last_put_in_order": self.last_optimised,
            "backup_running": self._backup_running,
        }

    async def async_pre_backup(self) -> None:
        """Hold writes for a backup; a write under way finishes first."""
        async with self._lock:
            self._backup_running = True

    def post_backup(self) -> bool:
        """Release writes; True when a write fell due meanwhile."""
        self._backup_running = False
        return self.write_waiting

    async def async_close(self) -> None:
        """Close the file in a worker thread."""
        async with self._lock:
            await self._job(self._close_sync)


def _drop_unreadable(connection: sqlite3.Connection) -> int:
    """Take out each record holding a value of the wrong kind, and say how
    many: a number that is none or is past all sense, a time or a date
    that is none, a list that is none. One such record would stop the
    whole page, or the set-up, that reads it (rule STOR-14). SQLite looks
    through the file itself, at the columns this version made: one a
    later version added is its own to judge."""
    # The names in each statement are this file's own, from LAYOUT.
    dropped = 0
    for table, columns in _columns().items():
        wrong = " OR ".join(
            f"({'' if required else f'{column} IS NOT NULL AND '}({_WRONG[kind].format(column)}))"
            for column, kind, required in columns
        )
        dropped += connection.execute(f"DELETE FROM {table} WHERE {wrong}").rowcount  # nosec B608
    for key, kind in _META_KINDS.items():
        wrong = _WRONG[kind].format("value")
        dropped += connection.execute(f"DELETE FROM meta WHERE key = ? AND ({wrong})", (key,)).rowcount  # nosec B608
    if dropped:
        LOGGER.warning("%d record(s) in the database could not be read and were taken out; the rest is kept", dropped)
    return dropped


# What a value of each kind looks like when it is wrong.
_WRONG = {
    "number": "typeof({0}) NOT IN ('integer', 'real') OR abs({0}) > 1e12",
    "words": "typeof({0}) != 'text'",
    "date": "typeof({0}) != 'text' OR length({0}) != 10 OR date({0}) IS NOT {0}",
    "time": "typeof({0}) != 'text' OR length({0}) < 19 OR julianday({0}) IS NULL",
    "list": "typeof({0}) != 'text' OR NOT json_valid({0}) OR json_type({0}) != 'array'",
    "names": "typeof({0}) != 'text' OR NOT json_valid({0}) OR json_type({0}) != 'object'",
}
_LISTS = frozenset({"where_lines", "delayed_by", "delaying", "slowest_steps", "lateness"})
_META_KINDS = {"last_saved_utc": "time", "versions": "names", "device_states": "names", OPTIMISED_KEY: "date"}


@functools.cache
def _columns() -> dict[str, list[tuple[str, str, bool]]]:
    """The columns of each table of records, as this version makes them:
    each one's name, the kind of value it holds, and whether it must hold
    one."""
    made = sqlite3.connect(":memory:")
    try:
        made.executescript(LAYOUT)
        found: dict[str, list[tuple[str, str, bool]]] = {}
        for (table,) in made.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name != 'meta'").fetchall():
            found[table] = [
                (column, _kind_of(column, declared), bool(required))
                for _place, column, declared, required, _default, _key in made.execute(f"PRAGMA table_info({table})")
                if column != "id"
            ]
        return found
    finally:
        made.close()


def _kind_of(column: str, declared: str) -> str:
    """The kind of value a column holds."""
    if declared in ("INTEGER", "REAL"):
        return "number"
    if column == "local_date":
        return "date"
    if column.endswith("_utc"):
        return "time"
    return "list" if column in _LISTS else "words"


def _strings(kept: str) -> list[str]:
    """The words of a list the file keeps; anything else in it is passed
    over."""
    return [entry for entry in json.loads(kept) if isinstance(entry, str)]


def _outline_from(kept: str | None) -> tuple[list[list[Any]] | None, str | None]:
    """A stall's outline as the file keeps it, and how it was taken; none
    for one not kept or not readable. A layout-18 outline is a list of
    steps, timed (rule CAUSE-11)."""
    if not kept:
        return None, None
    try:
        found = json.loads(kept)
    except ValueError:
        return None, None
    mode = "timed"
    if isinstance(found, dict):
        mode = str(found.get("mode") or "timed")
        found = found.get("steps")
    if not isinstance(found, list):
        return None, None
    steps = [step for step in found if _is_step(step)]
    return (steps, mode) if steps else (None, None)


def _is_step(step: Any) -> bool:
    """Whether a kept step can be read: its depth, kind, name and time."""
    return (
        isinstance(step, list) and len(step) == 4 and isinstance(step[0], int) and isinstance(step[1], str)
        and (step[2] is None or isinstance(step[2], str)) and isinstance(step[3], (int, float))
    )


def remove_files(folder: Path) -> None:
    """Delete the file and its folder, leaving any damaged files set
    aside for the person to look at (rule STOR-11). In a worker thread."""
    for name in (FILE, f"{FILE}-journal"):
        with contextlib.suppress(FileNotFoundError):
            (folder / name).unlink()
    with contextlib.suppress(OSError):
        folder.rmdir()


def _step_row(step: Step) -> list[Any]:
    """One of a run's longest steps as stored: where, what, how long,
    whether "at most", and the step inside a script it waited for,
    itself stored the same way (rules AUTO-09, STOR-04)."""
    return [step.path, step.kind, step.seconds, step.at_most, _step_row(step.inside) if step.inside else None]


def _is_run_step(row: Any) -> bool:
    """Whether a run's kept step can be read, and the step inside it."""
    return (
        isinstance(row, list) and len(row) >= 4 and isinstance(row[0], str) and isinstance(row[1], str)
        and isinstance(row[2], (int, float)) and (len(row) == 4 or not row[4] or _is_run_step(row[4]))
    )


def _step_from_row(row: list[Any]) -> Step:
    """A stored step read back. A step stored before the step inside a
    script was kept has four parts; the first of a run's takes the step
    inside from the run's own columns."""
    inside = row[4] if len(row) > 4 else None
    return Step(row[0], row[1], row[2], bool(row[3]), _step_from_row(inside) if inside else None)


def _run_from_row(r: Any) -> AutomationRun:
    """A stored run read back. Its slowest step is the first of its
    longest steps, which keeps every step inside a script; a run stored
    before the longest steps were kept falls back to its own columns."""
    steps = [_step_from_row(row) for row in json.loads(r[20]) if _is_run_step(row)]
    inside = Step(r[17], r[18], r[19]) if None not in (r[17], r[18], r[19]) else None
    if steps and steps[0].inside is None and inside is not None and steps[0].path == r[8]:
        # Stored before the step inside a script was kept with the
        # longest steps: its own columns still hold it.
        first = steps[0]
        steps[0] = Step(first.path, first.kind, first.seconds, first.at_most, inside)
    if steps:
        slowest: Step | None = steps[0]
    elif None not in (r[8], r[9], r[10]):
        slowest = Step(r[8], r[9], r[10], bool(r[14]), inside)
    else:
        slowest = None
    return AutomationRun(
        r[0], r[1], datetime.fromisoformat(r[2]), r[3], r[4], r[5], r[6], r[7],
        slowest,
        r[11], _strings(r[12]), _strings(r[13]), kind=r[15], called_by=r[16],
        slowest_steps=steps, trigger_at_most=bool(r[21]) if len(r) > 21 else False,
        trigger=r[22] if len(r) > 22 else "", held=_held(r[23]) if len(r) > 23 else [],
    )


def _held(kept: str) -> list[dict[str, Any]]:
    """The stalls that held a run, as kept; none when unreadable."""
    try:
        found = json.loads(kept)
    except ValueError:
        return []
    return [entry for entry in found if isinstance(entry, dict)] if isinstance(found, list) else []


def run_span(
    name: str,
    started: datetime,
    trigger_seconds: float | None,
    conditions_seconds: float,
    actions_seconds: float,
    integrations: list[str],
    entity_id: str = "",
    source: str = "",
    held: list[dict[str, Any]] | None = None,
) -> StoredRunSpan:
    """The stretch a run worked in, as its stalls were judged (rule
    AUTO-08): from its trigger to the end of its actions."""
    began = started - timedelta(seconds=trigger_seconds or 0.0)
    ended = started + timedelta(seconds=conditions_seconds + actions_seconds)
    return StoredRunSpan(name, began.isoformat(), ended.isoformat(), integrations, entity_id, source, held or [])
