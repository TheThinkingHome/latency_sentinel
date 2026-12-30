# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: custom_components/latency_sentinel/loop_watch.py, Version: 1.5.2 (2026-12-30)

"""How late Home Assistant's event loop runs, and each time it stalls.

Two measures run together while monitoring is on. A check is due each
second on a fixed schedule, and how late it ran is counted in its range:
that is the spread of how late Home Assistant runs (rules LOOP-01,
LOOP-02). The watchdog, from a thread of its own, sees each stall, times
it to within a tenth of a second and brings what Home Assistant was
running (rules LOOP-03, LOOP-09, CAUSE-01). The check does as little as
it can: two clocks and a count.
"""

from __future__ import annotations

import asyncio
import bisect
import contextlib
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, TypeVar

from homeassistant.const import EVENT_COMPONENT_LOADED
from homeassistant.core import CALLBACK_TYPE, CoreState, Event, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .alerts import Alerts
from .automations import AutomationRun, AutomationWatch
from .budget import Budget, BudgetStep
from .cause import (
    COLLECTION_SHARE,
    SEEN_BY_QUEUE,
    SEEN_BY_WORKERS,
    UNKNOWN,
    Cause,
    Frame,
    memory_cleared,
    mostly_collection,
    name_cause,
    piled_up,
    workers_busy,
)
from .const import (
    AUTOMATION_REFERENCES,
    CHANGE_COALESCE_SECONDS,
    AUTOMATIONS_PAUSED,
    DETECTION_AUTOMATIONS,
    DETECTION_STALLS,
    CONF_AUTOMATION_DELTA_HIGH,
    CONF_AUTOMATION_DELTA_LOW,
    CONF_DEVICE_DELTA_HIGH,
    CONF_DEVICE_DELTA_LOW,
    DELTAS,
    DEVICE_REFERENCES,
    CHECK_INTERVAL_SECONDS,
    DEFAULT_BUDGET_SECONDS,
    DEFAULT_FULL_DETAIL,
    DEFAULT_STORAGE_WRITE_MINUTES,
    DOMAIN,
    ISSUES_URL,
    LATENESS_RANGE_EDGES,
    LATENESS_RANGE_NAMES,
    LOGGER,
    OUTLINE_KIND,
    OUTLINE_SAMPLED,
    OUTLINE_TIMED,
    RECORDER_DOCS_URL,
    RECORDER_STOPPED_ISSUE,
    SIGNAL_UPDATED,
    STALL_FLOOR_SECONDS,
    STALLS_HELD_PER_DAY,
)
from .database import SAME_STALL_SECONDS, Batch, DayRecord, PeriodRecord, StallDatabase, StoredStall, run_span
from .events import RECORDER_BEHIND, RECORDER_STOPPED, HappeningLog
from .recorder_watch import STARTING, RecorderWatch, Writers, marker_class
from .recorder_watch import readable as recorder_readable
from .commands import CommandWatch, KeptCommand
from .outline import HeldWork, Steps, sampled_outline
from .responses import Answer, ResponseDay, ResponseWatch
from .device_states import DeviceStates
from .updates import OWN_TIMER_INTEGRATION, SLOW, USUAL_PACE, UpdateWatch
from .watchdog import LOOK_SECONDS, Watchdog, Sighting

T = TypeVar("T")

# How long after a late check the watchdog's report of the same stall
# is waited for, and how far apart the two may be and still be one
# stall: the watchdog reports a look or two after a stall ends
# (rule LOOP-03).
CHECK_STALL_SETTLE_SECONDS = 0.5
# The longest a late check waits for the watchdog's next look, in case
# its thread has ended.
WATCHDOG_LOOK_WAITED_SECONDS = 60.0
# How many of the watchdog's stall reports a late check is held up
# against (rule LOOP-03).
WATCHDOG_STALLS_REMEMBERED = 8


@dataclass(slots=True)
class Stall:
    """One stall: when it ended, how long it lasted, and its cause."""

    ended: datetime
    seconds: float
    during_start_up: bool
    cause: Cause = UNKNOWN
    seen_by: str = "watchdog"
    # The watchdog's look when the stall was seen; the budget may have
    # made it coarser (rule BUD-04).
    look_seconds: float = LOOK_SECONDS
    # How long Python cleared out memory inside the stall, if it did
    # (rule CAUSE-08).
    cleared_seconds: float | None = None
    # For a pile-up, the most pieces of work seen waiting their turn
    # (rule LOOP-12).
    waiting_peak: int | None = None
    # The timed steps inside it, in the order they began: depth, kind,
    # name and seconds (rule CAUSE-11).
    outline: tuple[tuple[int, str, str | None, float], ...] | None = None
    # How the outline was taken: each step timed, or the stack sampled
    # (rule CAUSE-11).
    outline_mode: str | None = None

    @property
    def local_date(self) -> str:
        """The day the stall ended, in Home Assistant's own time zone."""
        return dt_util.as_local(self.ended).date().isoformat()

    def stored(self) -> StoredStall:
        """The stall as the database keeps it."""
        cause = self.cause
        return StoredStall(
            self.local_date, self.ended.isoformat(), self.seconds, self.during_start_up, self.seen_by,
            cause.integration, cause.library, list(cause.where), cause.snapshots, self.look_seconds,
            self.cleared_seconds, self.waiting_peak, cause.working_on,
            outline=[list(step) for step in self.outline] if self.outline else None,
            outline_mode=self.outline_mode if self.outline else None,
        )

    @classmethod
    def from_stored(cls, stored: StoredStall) -> Stall:
        """A stall read back from the database."""
        cause = Cause(stored.integration, stored.library, tuple(stored.where), stored.snapshots, stored.working_on)
        return cls(
            datetime.fromisoformat(stored.ended_utc), stored.seconds, stored.during_start_up, cause, stored.seen_by,
            stored.look_seconds if stored.look_seconds is not None else LOOK_SECONDS,
            stored.cleared_seconds, stored.waiting_peak,
            tuple((int(d), str(k), n, float(t)) for d, k, n, t in stored.outline) if stored.outline else None,
            stored.outline_mode if stored.outline else None,
        )


@dataclass(slots=True)
class Tally:
    """Counts over a span of time: today, or since monitoring started."""

    checks: int = 0
    ranges: list[int] = field(default_factory=lambda: [0] * len(LATENESS_RANGE_NAMES))
    stalls: int = 0
    start_up_stalls: int = 0
    worst_seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        """Return the tally as plain data for the diagnostics download."""
        return {
            "checks": self.checks,
            "stalls": self.stalls,
            "start_up_stalls": self.start_up_stalls,
            "worst_stall_seconds": round(self.worst_seconds, 4),
            "lateness": dict(zip(LATENESS_RANGE_NAMES, self.ranges, strict=True)),
        }



@callback
def _is_own_timer_integration(data: Mapping[str, Any]) -> bool:
    """Only Command Line, or one of its platforms, loading (rule LOOP-15)."""
    return str(data.get("component", "")).split(".")[0] == OWN_TIMER_INTEGRATION

class LoopWatch:
    """Watches how late Home Assistant's event loop runs, while on."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Hold the record; nothing runs until start is called."""
        self.hass = hass
        self.interval = CHECK_INTERVAL_SECONDS
        self.monitoring_since: datetime | None = None
        self.since_start = Tally()
        self.today = Tally()
        self.today_date: date | None = None
        self.today_stalls: list[Stall] = []
        self.last_stall: Stall | None = None
        self.cost_total_seconds = 0.0
        self.cost_longest_seconds = 0.0
        self.cost_checks = 0
        self._due = 0.0
        self._handle: asyncio.TimerHandle | None = None
        self._unsub_midnight: CALLBACK_TYPE | None = None
        self._unsub_own_cost: CALLBACK_TYPE | None = None
        # Where the last clock hour began: the processor time used then,
        # and when (rule LOOP-08).
        self._hour_mark: tuple[float, datetime] | None = None
        # The processor time used in the last full clock hour, measured,
        # and the stretch it covers.
        self.last_hour: tuple[float, datetime, datetime] | None = None
        # When the watchdog's last few stalls were reported: a stall
        # reported just after a late check must not hide one reported
        # just before it (rule LOOP-03).
        self._watchdog_stalls_at: deque[float] = deque(maxlen=WATCHDOG_STALLS_REMEMBERED)
        self._recorder_unreadable_said = False
        # Each pile-up and each hold of all of Python recorded, from before
        # it began, and each stall, from when it was last seen, to when it
        # was reported, in the loop's time: a late check inside one is it.
        self._told_spans: deque[tuple[float, float]] = deque(maxlen=WATCHDOG_STALLS_REMEMBERED)
        self._settling: set[asyncio.TimerHandle] = set()
        self.database: StallDatabase | None = None
        # The options Latency Sentinel was set up with, so a change to the
        # announcements alone is told apart (rule NOTE-01).
        self.options_set_up: dict[str, Any] = {}
        # How long setting up took, and Latency Sentinel's own work in it
        # (rule LOOP-08).
        self.set_up: dict[str, Any] | None = None
        self.save_minutes = DEFAULT_STORAGE_WRITE_MINUTES
        # The alert floors' deltas, by setting (rule CFG-08); a missing one
        # is its default.
        self.deltas: dict[str, float] = {}
        self._unsub_save: CALLBACK_TYPE | None = None
        self._unwritten_stalls: list[Stall] = []
        self._unwritten_days: list[DayRecord] = []
        self._write_lock = asyncio.Lock()
        self._today_processor_base = 0.0
        self._today_processor_mark = 0.0
        self.processor_seconds_per_hour: float | None = None
        self.watchdog = Watchdog(hass.loop, self._stall_ended, self._python_held, self._piled_up, self._workers_busy)
        # Only stalls hold up a run; a wait for the workers does not
        # count against it (rule LOOP-13).
        self.automations = AutomationWatch(
            hass, lambda: [stall for stall in self.today_stalls if stall.seen_by != SEEN_BY_WORKERS]
        )
        # What happened in Home Assistant, kept beside the stalls (rule
        # EVT-01). It listens from setup to unload, whether or not
        # Monitoring is on.
        self.happenings = HappeningLog(hass, on_note=self.mark_changed)
        # The change marker (rule DASH-10): a count of the changes a person
        # would want to see, sent to each open dashboard so its Refresh
        # lights up. Started from the clock, so a restart never moves it
        # backwards past a page's snapshot.
        self.change_marker = int(time.time() * 1000)
        self._change_listeners: list[Callable[[int], None]] = []
        self._change_handle: asyncio.TimerHandle | None = None
        self.budget = Budget(self, DEFAULT_BUDGET_SECONDS, DEFAULT_FULL_DETAIL)
        # Integrations' updates, timed while monitoring is on (rule LOOP-15).
        self.updates = UpdateWatch(self._update_line)
        self._updates_unreadable_said = False
        self._unsub_component: CALLBACK_TYPE | None = None
        # Commands Home Assistant held, timed while monitoring is on
        # (rule LOOP-16).
        self.commands = CommandWatch(
            hass, self._command_line, self.stalls_since,
            self.automations.started_by, self.updates.updating, self.automations.source_of,
        )
        self.writers: Writers | None = None
        self._commands_unreadable_said = False
        self._askers_unreadable_said = False
        # The stopwatch at Home Assistant's hand-off points, for each
        # stall's outline (rule CAUSE-11).
        self.steps = Steps()
        self._steps_unreadable_said = False
        self.watchdog.cleanups.on_loop = self.steps.garbage_collected
        # How the stall outline is kept now: timed, sampled or off, set by
        # the budget and the setting (rules BUD-11, CFG-07).
        self.outline_mode = OUTLINE_TIMED
        # Device Sentinel's measure of each device's answer, heard while
        # monitoring is on (rule LOOP-17).
        self.responses = ResponseWatch(hass, self._command_line, self.stalls_since)
        # What Device Sentinel says of each device now (rule LOOP-20).
        self.device_states = DeviceStates(hass, self._device_sentinel_line)
        self.responses.on_confirmed = self.device_states.answered
        self.commands.on_command = self.responses.note
        # A command, an answer or an automation run kept lights Refresh on
        # an open dashboard (rule DASH-10).
        self.commands.on_kept = self.mark_changed
        self.commands.state_of = self.device_states.state_of
        # The step of the run that sent each command (rule LOOP-19).
        self.automations.on_steps = self.commands.name_steps
        self.responses.on_kept = self.mark_changed
        self.automations.on_kept = self.mark_changed
        # The alerts as events (rule NOTE-05), told of each thing measured.
        self.alerts = Alerts(hass)
        self.responses.on_alert = self.alerts.answer
        self.commands.on_alert = self.alerts.command
        self.automations.on_alert = self.alerts.run
        # Commands from an automation with no id still name it (rule
        # LOOP-19).
        self.commands.has_no_id = self.automations.has_no_id

    @property
    def monitoring(self) -> bool:
        """Whether the check is scheduled."""
        return self._handle is not None

    @callback
    def start(self) -> None:
        """Schedule the first check and listen for midnight (rule LOOP-01)."""
        if self.monitoring:
            return
        loop = self.hass.loop
        self.monitoring_since = dt_util.utcnow()
        self.since_start = Tally()
        self._start_today_if_new_day()
        self._due = loop.time() + self.interval
        self._handle = loop.call_at(self._due, self._check)
        self._unsub_midnight = async_track_time_change(
            self.hass, self._midnight, hour=0, minute=0, second=0
        )
        self.budget.apply()
        self._find_recorder()
        self._time_updates()
        self._time_commands()
        if self.outline_mode == OUTLINE_TIMED:
            self._time_steps()
        self.responses.start()
        self.device_states.start()
        self.watchdog.start()
        self.automations.start()
        self.budget.start()
        self._hour_mark = (self.own_processor_seconds(), dt_util.utcnow())
        # On each clock minute the budget notes the cost; on each quarter
        # hour the sensor takes the budget's 15-minute figure, and on the
        # hour the last hour's time (rules LOOP-08, BUD-02).
        self._unsub_own_cost = async_track_time_change(self.hass, self._on_minute, second=0)
        if self.database is not None:
            self._unsub_save = async_track_time_interval(
                self.hass, self._save_due, timedelta(minutes=self.save_minutes)
            )
        LOGGER.debug("Monitoring started, one check each %s s", self.interval)
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    @callback
    def set_outline(self, mode: str) -> None:
        """Keep the stall outline as the budget and the setting say:
        each step timed, the stall's stack sampled by the watchdog, or
        none (rules BUD-11, CFG-07)."""
        self.outline_mode = mode
        self.watchdog.sampling = mode == OUTLINE_SAMPLED
        if not self.monitoring:
            return
        if mode == OUTLINE_TIMED:
            self._time_steps()
        else:
            self.steps.uninstall()

    @callback
    def alert_curves(self) -> dict[str, tuple[tuple[float, float], tuple[float, float]]]:
        """Each learned kind's deltas and reference times (rule CFG-08):
        automations by theirs, a device and a command with its answer by
        the device's."""
        def chosen(key: str) -> float:
            default, (low, high), _step = DELTAS[key]
            value = self.deltas.get(key, default)
            return min(max(float(value), low), high) if isinstance(value, (int, float)) else default

        automation = ((chosen(CONF_AUTOMATION_DELTA_LOW), chosen(CONF_AUTOMATION_DELTA_HIGH)), AUTOMATION_REFERENCES)
        device = ((chosen(CONF_DEVICE_DELTA_LOW), chosen(CONF_DEVICE_DELTA_HIGH)), DEVICE_REFERENCES)
        return {"automations_delayed": automation, "device_latency": device, "combined_latency": device}

    def change_settings(
        self, save_minutes: int, seconds_per_hour: float, full_detail: list[str], outline: bool | None = None,
        deltas: dict[str, float] | None = None,
    ) -> None:
        """Take changed settings while running, so nothing is set up again
        and the dashboard stays open (rule CFG-05): the write interval
        from now, the budget at its next decision, the deltas by working
        the alert floors out again (rule CFG-08)."""
        if deltas is not None and deltas != self.deltas:
            self.deltas = dict(deltas)
            self.hass.async_create_background_task(self.async_learn_normals(write_first=False), f"{DOMAIN} normals")
        if save_minutes != self.save_minutes:
            self.save_minutes = save_minutes
            if self._unsub_save is not None:
                self._unsub_save()
                self._unsub_save = async_track_time_interval(
                    self.hass, self._save_due, timedelta(minutes=self.save_minutes)
                )
        self.budget.change(seconds_per_hour, full_detail, outline)
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    def _find_recorder(self) -> None:
        """Give the watchdog the recorder's line to watch (rule LOOP-14):
        none when the recorder is not set up; said once in the log when it
        cannot be read. A card left from before Home Assistant restarted
        is cleared: the recorder is recording again."""
        watchdog = self.watchdog
        watchdog.recorder = None
        watchdog.recorder_stopped_said = False
        ir.async_delete_issue(self.hass, DOMAIN, RECORDER_STOPPED_ISSUE)
        if "recorder" not in self.hass.config.components:
            return
        try:
            from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415

            instance = get_instance(self.hass)
        except (ImportError, KeyError):
            instance = None
        marker = marker_class()
        if instance is None or marker is None or not recorder_readable(instance):
            if not self._recorder_unreadable_said:
                self._recorder_unreadable_said = True
                LOGGER.warning(
                    "Latency Sentinel could not read the recorder's line of writes, so the recorder falling "
                    "behind is not recorded; every stall still is. Home Assistant may have changed how the "
                    "recorder keeps them. Please report this at %s with your Home Assistant version.",
                    ISSUES_URL,
                )
            return
        self.writers = Writers(self.hass, instance)
        watchdog.recorder = RecorderWatch(instance, marker)
        watchdog.on_writers = self._count_writers
        watchdog.on_recorder_behind = self._recorder_behind
        watchdog.on_recorder_stopped = self._recorder_stopped

    @callback
    def _recorder_behind(self, behind: float, lasted: float, peak: int, cause: str, step: str) -> None:
        """Keep a time the recorder fell behind (rule LOOP-14): how far
        behind history fell and for how long, to the millisecond, the most
        writes waiting, what held the database, the step the recorder was
        seen on most, and what filled its line, each if known."""
        if not self.monitoring:
            return
        # A backup, an upgrade or a start explains the line by itself.
        named = self.writers.named() if self.writers is not None and not cause and step != STARTING else None
        filled = f"|{named[0]}|{named[1]}|{named[2]}" if named else ""
        self.happenings.note(
            RECORDER_BEHIND, cause, f"{round(behind * 1000)}|{round(lasted * 1000)}|{peak}|{step}{filled}"
        )

    @callback
    def _count_writers(self, counting: bool) -> None:
        """Count what fills the recorder's line while it is behind, and
        stop when it no longer is (rule LOOP-14)."""
        if self.writers is None:
            return
        if counting and self.monitoring and self.hass.state is CoreState.running:
            self.writers.start()
        else:
            self.writers.stop()

    def _time_updates(self) -> None:
        """Put the stopwatch around integrations' updates (rule LOOP-15).
        A place not as expected is left alone, said once in the log.
        Command Line's own timer is timed once Command Line is loaded."""
        self.updates.install()
        if OWN_TIMER_INTEGRATION in self.hass.config.components:
            self.updates.install_own_timers()
        elif self._unsub_component is None:
            self._unsub_component = self.hass.bus.async_listen(
                EVENT_COMPONENT_LOADED, self._component_loaded, event_filter=_is_own_timer_integration
            )
        if self.updates.unreadable and not self._updates_unreadable_said:
            self._updates_unreadable_said = True
            LOGGER.warning(
                "Latency Sentinel could not time %s, so slow or failing updates there are not recorded;"
                " everything else still is. Home Assistant may have changed how integrations update."
                " Please report this at %s with your Home Assistant version.",
                " and ".join(self.updates.unreadable), ISSUES_URL,
            )

    @callback
    def _device_sentinel_line(self, kind: str, subject: str, detail: str) -> None:
        """An outage Device Sentinel announced, or its end, kept for the
        Stalls list while monitoring (rule LOOP-20)."""
        if self.monitoring:
            self.happenings.note(kind, subject, detail)

    @callback
    def _component_loaded(self, _event: Event) -> None:
        """Command Line, or one of its platforms, has loaded: time its
        own timer, if updates are being timed."""
        if self.updates.entities:
            self.updates.install_own_timers()

    def _time_commands(self) -> None:
        """Put the stopwatch around commands (rule LOOP-16). A place not
        as expected is left alone, said once in the log."""
        self.commands.install()
        if self.commands.unreadable and not self._commands_unreadable_said:
            self._commands_unreadable_said = True
            LOGGER.warning(
                "Latency Sentinel could not time %s, so commands Home Assistant held are not recorded;"
                " everything else still is. Home Assistant may have changed how commands reach integrations."
                " Please report this at %s with your Home Assistant version.",
                " and ".join(self.commands.unreadable), ISSUES_URL,
            )
        if self.commands.askers_unreadable and not self._askers_unreadable_said:
            self._askers_unreadable_said = True
            LOGGER.warning(
                "Latency Sentinel could not read where actions are asked for, so a command an integration sent"
                " itself shows its sender as not known; everything else is still recorded. Home Assistant may have"
                " changed how actions are called. Please report this at %s with your Home Assistant version.",
                ISSUES_URL,
            )

    def _time_steps(self) -> None:
        """Put the stopwatch at Home Assistant's hand-off points, for each
        stall's outline (rule CAUSE-11). A place not as expected is left
        alone, said once in the log."""
        self.steps.install()
        if self.steps.unreadable and not self._steps_unreadable_said:
            self._steps_unreadable_said = True
            LOGGER.warning(
                "Latency Sentinel could not time %s, so a stall's outline leaves those steps out;"
                " everything else is still recorded. Home Assistant may have changed this part of its code."
                " Please report this at %s with your Home Assistant version.",
                " and ".join(self.steps.unreadable), ISSUES_URL,
            )

    @callback
    def _command_line(self, kind: str, integration: str, detail: str, at: datetime) -> None:
        """Keep a command Home Assistant held (rule LOOP-16), or the
        device's answer to one (rule LOOP-17)."""
        if self.monitoring:
            self.happenings.note(kind, integration, detail, at)

    @callback
    def _update_line(self, kind: str, integration: str, detail: str) -> None:
        """Keep an integration's updates starting or ending a time of
        failing or of being slow (rule LOOP-15)."""
        self.happenings.note(kind, integration, detail)
        if kind in (SLOW, USUAL_PACE):
            parts = detail.split("|")
            with contextlib.suppress(Exception):
                if kind == SLOW:
                    self.alerts.update(True, integration, parts[0], _seconds(parts[1]), _seconds(parts[3]), _seconds(parts[2]))
                else:
                    self.alerts.update(False, integration, parts[0], _seconds(parts[2]), None, slow_updates=int(parts[1]))

    @callback
    def _recorder_stopped(self) -> None:
        """The recorder stopped recording while Home Assistant runs: kept,
        and a card in Settings until Home Assistant restarts (rule
        LOOP-14). Stopping as Home Assistant stops is not told."""
        if not self.monitoring or self.hass.state is not CoreState.running:
            self.watchdog.recorder_stopped_said = False
            return
        self.happenings.note(RECORDER_STOPPED)
        ir.async_create_issue(
            self.hass, DOMAIN, RECORDER_STOPPED_ISSUE, is_fixable=False, is_persistent=False,
            severity=ir.IssueSeverity.ERROR, translation_key=RECORDER_STOPPED_ISSUE,
            learn_more_url=RECORDER_DOCS_URL,
        )

    @callback
    def stop(self) -> None:
        """Cancel the check and the midnight listener and tell the
        watchdog to stop: nothing is left scheduled, listening or
        running (rule LOOP-06)."""
        self.updates.uninstall()
        if self._unsub_component is not None:
            self._unsub_component()
            self._unsub_component = None
        self.commands.uninstall()
        self.steps.uninstall()
        self.responses.stop()
        self.device_states.stop()
        self.budget.stop()
        self.watchdog.stop()
        if self.writers is not None:
            self.writers.stop()
        self.automations.stop()
        for handle in self._settling:
            handle.cancel()
        self._settling = set()
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        if self._unsub_midnight is not None:
            self._unsub_midnight()
            self._unsub_midnight = None
        if self._unsub_own_cost is not None:
            self._unsub_own_cost()
            self._unsub_own_cost = None
        if self._unsub_save is not None:
            self._unsub_save()
            self._unsub_save = None
        self._hour_mark = None
        self.processor_seconds_per_hour = None
        self.last_hour = None
        self.monitoring_since = None
        LOGGER.debug("Monitoring stopped")
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    @callback
    def _check(self) -> None:
        """Measure how late this check ran, then schedule the next.

        The next check is due one interval after this one was due, so
        the schedule does not drift; a check that ran a whole interval
        late or more is not followed by catch-up checks (rule LOOP-01).
        """
        started = time.perf_counter()
        loop = self.hass.loop
        ran_at = loop.time()
        lateness = max(0.0, ran_at - self._due)
        self._count(lateness)
        self._due += self.interval
        if self._due <= ran_at:
            self._due = ran_at + self.interval
        self._handle = loop.call_at(self._due, self._check)
        spent = time.perf_counter() - started
        self.cost_checks += 1
        self.cost_total_seconds += spent
        if spent > self.cost_longest_seconds:
            self.cost_longest_seconds = spent

    @callback
    def _count(self, lateness: float) -> None:
        """Count a check in its range of lateness (rule LOOP-02). A check
        late by the floor or more is held up against the watchdog's
        stalls a moment later (rule LOOP-03)."""
        position = bisect.bisect_right(LATENESS_RANGE_EDGES, lateness)
        for tally in (self.since_start, self.today):
            tally.checks += 1
            tally.ranges[position] += 1
        if lateness >= STALL_FLOOR_SECONDS:
            ran_at = self.hass.loop.time()
            handle = self.hass.loop.call_later(CHECK_STALL_SETTLE_SECONDS, self._settle_late_check, ran_at, lateness)
            self._settling.add(handle)

    @callback
    def _settle_late_check(self, ran_at: float, lateness: float) -> None:
        """Record a late check as a stall when the watchdog reported none
        across it (rule LOOP-03).

        The watchdog reports a stall a look or two after it ends, and the
        check runs as it ends, so a watchdog stall reported within the
        settling time either side of the check is the same stall. One
        that is not was held where the watchdog could not look, or was
        two shorter stalls back to back, so its cause is unknown and its
        length is the check's lateness, a lower bound.
        """
        self._settling = {handle for handle in self._settling if not handle.cancelled() and handle.when() > self.hass.loop.time()}
        if not self.monitoring:
            return
        if any(abs(reported - ran_at) <= CHECK_STALL_SETTLE_SECONDS for reported in self._watchdog_stalls_at):
            return
        if any(began <= ran_at <= ended for began, ended in self._told_spans):
            return
        queue = self.watchdog.queue
        # A hold of all of Python straight after the stall keeps the
        # watchdog from its look, and it has not told of the stall yet.
        not_looked = self.watchdog.looked_at <= ran_at and self.hass.loop.time() - ran_at < WATCHDOG_LOOK_WAITED_SECONDS
        if (queue is not None and queue.piling) or self.watchdog.hold_waiting or not_looked:
            # Work is still piling up, or a garbage collection that let go
            # of Python for a moment is still going: the check was late in
            # it, and it is recorded when it ends (rules LOOP-10, LOOP-12).
            # Settled again then.
            handle = self.hass.loop.call_later(CHECK_STALL_SETTLE_SECONDS, self._settle_late_check, ran_at, lateness)
            self._settling.add(handle)
            return
        cause = self._seen_once_during(ran_at - lateness, ran_at)
        collected = self.watchdog.cleanups.inside(ran_at - lateness, ran_at)
        if collected is not None:
            cause = mostly_collection(cause, lateness, *collected)
        self.record_stall(lateness, cause, seen_by="check", cleared_seconds=collected[0] if collected else None)

    def _told_span(self, now: float, seconds: float) -> tuple[float, float]:
        """The stretch a stall just told of accounts for: a check late in
        it is the same stall (rule LOOP-03)."""
        return now - seconds - 2 * self.watchdog.look - CHECK_STALL_SETTLE_SECONDS, now

    def _seen_once_during(self, began: float, ended: float) -> Cause:
        """The cause from a look that saw the loop busy once inside this
        stretch, or unknown (rules CAUSE-01, CAUSE-05)."""
        for seen_at, snapshot in reversed(list(self.watchdog.seen_once)):
            if began - self.watchdog.look <= seen_at <= ended:
                return name_cause([snapshot])
        return UNKNOWN

    @callback
    def _stall_ended(
        self, seconds: float, snapshots: list[list[Frame]], collected: tuple[float, int] | None = None,
        sampled: list[tuple[float, tuple[tuple[str, str | None], ...]]] | None = None,
        work: HeldWork | None = None, sighting: Sighting | None = None,
    ) -> None:
        """Take a stall from the watchdog, at or past the floor
        (rule LOOP-03), with how long Python collected garbage inside it,
        if it did, which names it when that was most of it (rule
        CAUSE-08). One that arrives after monitoring was
        switched off is dropped."""
        if seconds < STALL_FLOOR_SECONDS or not self.monitoring:
            return
        now = self.hass.loop.time()
        self._watchdog_stalls_at.append(now)
        # The steps that ran inside it: timed, those of the piece of work
        # that held the loop and of no other; or sampled by the watchdog while it
        # lasted (rule CAUSE-11).
        mode: str | None = None
        outline = None
        began = sighting.began if sighting is not None else None
        ended = sighting.ended if sighting is not None else None
        timed = self.outline_mode == OUTLINE_TIMED and self.steps.installed and sighting is not None
        if timed and sighting is not None:
            began, ended = self.steps.span(sighting, work)
            seconds = ended - began
        if sighting is not None:
            # A hold of all of Python straight after the stall makes the
            # watchdog late to tell of it: a check late since it was last
            # seen is this stall (rule LOOP-03).
            self._told_spans.append((sighting.last, now))
        if collected is not None and began is not None and ended is not None:
            # The watchdog counted from a look before the stall to a look
            # after it: only what fell inside the stall is the stall's.
            collected = self.watchdog.cleanups.inside(began, ended)
        if timed and sighting is not None:
            outline = self.steps.outline(seconds, sighting, work)
            mode = OUTLINE_TIMED
        elif self.outline_mode == OUTLINE_SAMPLED and sampled is not None:
            outline = sampled_outline(sampled, seconds, collected[0] if collected else 0.0)
            mode = OUTLINE_SAMPLED
        cause, cleared = name_cause(snapshots), None
        if collected is not None:
            cleared = min(collected[0], seconds)
            cause = mostly_collection(cause, seconds, cleared, collected[1])
        self.record_stall(
            seconds, cause, cleared_seconds=cleared, outline=outline, outline_mode=mode, ended_at=ended,
        )

    @callback
    def _python_held(
        self, seconds: float, snapshot: list[Frame], elsewhere: Cause | None, cleanup: tuple[float, int] | None,
        ended: float | None = None,
    ) -> None:
        """Take a stall that held the whole of Python, from the watchdog's
        late look (rule LOOP-10), with how much of it Python collected
        garbage for, which is named as the cause when it was most of the
        hold (rule CAUSE-07). A hold that was not the loop's own is named
        as the watchdog judged it; otherwise the snapshot taken on waking
        names it (rule CAUSE-06)."""
        self.watchdog.hold_waiting = False
        if seconds < STALL_FLOOR_SECONDS or not self.monitoring:
            return
        now = self.hass.loop.time()
        self._watchdog_stalls_at.append(now)
        self._told_spans.append(self._told_span(now, seconds))
        cleared = min(cleanup[0], seconds) if cleanup is not None else None
        if cleanup is not None and cleanup[0] >= seconds * COLLECTION_SHARE:
            cause, cleared = memory_cleared(*cleanup), None
        elif elsewhere is not None:
            cause = elsewhere
        else:
            cause = name_cause([snapshot])
        self.record_stall(seconds, cause, seen_by="held", cleared_seconds=cleared, ended_at=ended)

    @callback
    def _piled_up(
        self, seconds: float, peak: int, owners: list[tuple[str, int]], ended: float | None = None
    ) -> None:
        """Take a pile-up from the watchdog: a piece of work that waited
        its turn at two looks or more while no one piece held the loop,
        named for whose work was waiting (rule LOOP-12)."""
        if seconds < STALL_FLOOR_SECONDS or not self.monitoring:
            return
        now = self.hass.loop.time()
        self._watchdog_stalls_at.append(now)
        self._told_spans.append(self._told_span(now, seconds))
        self.record_stall(seconds, piled_up(owners), seen_by=SEEN_BY_QUEUE, waiting_peak=peak, ended_at=ended)

    @callback
    def _workers_busy(
        self, seconds: float, peak: int, owners: list[tuple[str, int]], ended: float | None = None
    ) -> None:
        """Take a wait for the worker threads from the watchdog: jobs
        waiting with every worker busy, named for whose jobs held the
        workers (rule LOOP-13). Home Assistant still responded, so it is
        listed but not counted as a stall."""
        if seconds < STALL_FLOOR_SECONDS or not self.monitoring:
            return
        self.record_stall(seconds, workers_busy(owners), seen_by=SEEN_BY_WORKERS, waiting_peak=peak, ended_at=ended)

    @callback
    def stalls_since(self, since: datetime) -> list[Stall]:
        """Today's stalls that ended at or after a moment, newest first,
        waits for the workers left out. Read from the newest back, so an
        answer from Device Sentinel costs the same on a day of 5,000
        stalls as on a quiet one (rule LOOP-17)."""
        found: list[Stall] = []
        for stall in reversed(self.today_stalls):
            if stall.ended < since:
                break
            if stall.seen_by != SEEN_BY_WORKERS:
                found.append(stall)
        return found

    def record_stall(
        self, seconds: float, cause: Cause, seen_by: str = "watchdog", cleared_seconds: float | None = None,
        waiting_peak: int | None = None, outline: list[tuple[int, str, str | None, float]] | None = None,
        outline_mode: str | None = None, ended_at: float | None = None,
    ) -> None:
        """Record one stall, kept apart while starting, and listed up to
        the day's limit (rules LOOP-04, LOOP-07). `ended_at` is when it
        ended on the loop's clock: its report waits its turn behind other
        work, and can come much later (rule LOOP-09)."""
        during_start_up = self.hass.state is not CoreState.running
        stall = Stall(
            self._ended_utc(ended_at), seconds, during_start_up, cause, seen_by, self.watchdog.look,
            round(cleared_seconds, 4) if cleared_seconds else None, waiting_peak,
            tuple(outline) if outline else None, outline_mode if outline else None,
        )
        # A wait for the workers is listed but is not a stall: Home
        # Assistant still responded (rule LOOP-13).
        counted = seen_by != SEEN_BY_WORKERS
        for tally in (self.since_start, self.today) if counted else ():
            if during_start_up:
                tally.start_up_stalls += 1
            else:
                tally.stalls += 1
                tally.worst_seconds = max(tally.worst_seconds, seconds)
        # Kept in the order they ended, which is nearly always the order
        # they are reported in.
        place = len(self.today_stalls)
        while place and self.today_stalls[place - 1].ended > stall.ended:
            place -= 1
        self.today_stalls.insert(place, stall)
        if len(self.today_stalls) > STALLS_HELD_PER_DAY:
            del self.today_stalls[0]
        self._unwritten_stalls.append(stall)
        with contextlib.suppress(Exception):
            self.alerts.stall(stall)
        self.mark_changed()
        if not during_start_up and counted:
            if self.last_stall is None or self.last_stall.ended <= stall.ended:
                self.last_stall = stall
            async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    def _ended_utc(self, ended_at: float | None) -> datetime:
        """A time on the loop's clock as a time of day; now when there is
        none, or when it fell before the midnight that began today, whose
        record this is."""
        now = dt_util.utcnow()
        if ended_at is None:
            return now
        ended = now - timedelta(seconds=max(self.hass.loop.time() - ended_at, 0.0))
        return ended if dt_util.as_local(ended).date() == dt_util.as_local(now).date() else now

    @callback
    def _midnight(self, now: datetime) -> None:
        """Start today's record again at local midnight (rule LOOP-05),
        and write yesterday's to the database (rule STOR-05)."""
        if self.today_date is not None and self.today_date != dt_util.now().date():
            self._unwritten_days.append(self._day_record())
        self._start_today_if_new_day()
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)
        self._write_soon()
        # Yesterday's normals once yesterday is written (rule NOTE-04).
        self.hass.async_create_background_task(self._async_after_midnight(), f"{DOMAIN} after midnight")

    async def _async_after_midnight(self) -> None:
        """Yesterday's normals, then the file put in order when a week has
        passed (rules NOTE-04, STOR-13)."""
        await self.async_learn_normals()
        if self.database is not None:
            await self.database.async_optimise_if_due()

    async def async_learn_normals(self, write_first: bool = True) -> None:
        """Work out each device's and automation's normal from yesterday,
        after anything still held for it is written (rule NOTE-04)."""
        if self.database is None or not self.database.is_open:
            return
        if write_first:
            await self.async_write()
        yesterday = dt_util.now().date() - timedelta(days=1)
        try:
            self.alerts.normals = await self.database.async_normals(yesterday, self.alert_curves())
        except Exception:  # noqa: BLE001 - the alerts wait a day rather than stop the watch
            LOGGER.debug("Could not work out the normals", exc_info=True)
            return
        self.alerts.normals_from = yesterday.isoformat()

    @callback
    def _start_today_if_new_day(self) -> None:
        """Clear today's record when the local date has moved on."""
        current = dt_util.now().date()
        if current == self.today_date:
            return
        self.today_date = current
        self.today = Tally()
        self.today_stalls = []
        self.last_stall = None
        self.automations.new_day()
        self.budget.new_day()
        self.updates.new_day()
        self.commands.new_day()
        self.responses.new_day()
        self._today_processor_base = 0.0
        self._today_processor_mark = self.own_processor_seconds()

    def own_processor_seconds(self) -> float:
        """All the processor time Latency Sentinel has used since it was
        loaded: its checks on the event loop, its watchdog's thread, its
        reading of automation runs, its database writes, its alerts and
        its stopwatch at Home Assistant's hand-off points (rule LOOP-08)."""
        written = self.database.write_processor_seconds if self.database is not None else 0.0
        return (
            self.cost_total_seconds + self.watchdog.thread_cpu_seconds + self.automations.processor_seconds + written
            + self.alerts.processor_seconds + self.steps.processor_seconds
        )

    @callback
    def _on_minute(self, now: datetime) -> None:
        """Let the budget note the cost each minute; on the quarter hour,
        give the sensor the budget's figure over the last 15 minutes, and
        on the hour, the time used over the hour (rules LOOP-08, BUD-02)."""
        self.budget.note()
        local = dt_util.as_local(now)
        if local.minute % 15:
            return
        # No figure until the last 15 minutes are measured in full, so the
        # minutes of a start never stand for a quarter hour (rule LOOP-08).
        if self.budget.fully_measured:
            self.processor_seconds_per_hour = self.budget.measured_per_hour
        if local.minute == 0 and self._hour_mark is not None:
            used = self.own_processor_seconds()
            # Kept in UTC, as the diagnostics label it; the sensor shows
            # it in local time.
            at = dt_util.as_utc(now)
            self.last_hour = (used - self._hour_mark[0], self._hour_mark[1], at)
            self._hour_mark = (used, at)
            self._write_soon()
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    def processor_seconds_by_kind(self) -> dict[str, float]:
        """The processor time each kind of detection the budget can cut
        back has used, for choosing what to give up (rule BUD-03)."""
        return {
            DETECTION_STALLS: self.watchdog.thread_cpu_seconds,
            DETECTION_AUTOMATIONS: self.automations.processor_seconds,
            OUTLINE_KIND: self.steps.processor_seconds,
        }

    def check_delay_microseconds(self) -> tuple[float, float]:
        """The mean and the longest time one check held the event loop."""
        mean = self.cost_total_seconds / self.cost_checks if self.cost_checks else 0.0
        return round(mean * 1e6, 1), round(self.cost_longest_seconds * 1e6, 1)

    def cost(self) -> dict[str, Any]:
        """Return Latency Sentinel's own cost since it was loaded
        (rule LOOP-08)."""
        check_mean = self.cost_total_seconds / self.cost_checks if self.cost_checks else 0.0
        return {
            "counted_since": "Latency Sentinel was loaded",
            "check_on_event_loop": {
                "checks": self.cost_checks,
                "mean_microseconds": round(check_mean * 1e6, 2),
                "longest_microseconds": round(self.cost_longest_seconds * 1e6, 2),
                "total_milliseconds": round(self.cost_total_seconds * 1e3, 3),
            },
            "watchdog_thread": {
                "looks": self.watchdog.looks,
                "look_seconds": self.watchdog.look,
                "processor_milliseconds": round(self.watchdog.thread_cpu_seconds * 1e3, 3),
                "memory_clearings_heard": self.watchdog.cleanups.count,
                "look_microseconds": self.watchdog.look_parts.as_dict(
                    self.watchdog.looks, self.watchdog.thread_cpu_seconds
                ),
            },
            "automation_runs": {
                "runs_read": self.automations.runs_read,
                "processor_milliseconds": round(self.automations.processor_seconds * 1e3, 3),
            },
            # The stopwatch at Home Assistant's hand-off points: calls
            # timed, the steps kept now, and the processor time added,
            # from one call's cost measured when it was put in place
            # (rule CAUSE-11).
            "outline_steps": {
                "mode": self.outline_mode,
                "timing": self.steps.installed,
                "sampling": self.watchdog.sampling,
                "calls_timed": self.steps.calls,
                "steps_held": len(self.steps.kept),
                "microseconds_a_call": round(self.steps.call_seconds * 1e6, 3),
                "processor_milliseconds": round(self.steps.processor_seconds * 1e3, 3),
            },
            "database_writes": {
                "writes": self.database.writes if self.database is not None else 0,
                "processor_milliseconds": round(
                    (self.database.write_processor_seconds if self.database is not None else 0.0) * 1e3, 3
                ),
            },
            "processor_seconds_per_hour": (
                round(self.processor_seconds_per_hour, 3) if self.processor_seconds_per_hour is not None else None
            ),
            "processor_seconds_per_minute": (
                round(self.processor_seconds_per_hour / 60, 4) if self.processor_seconds_per_hour is not None else None
            ),
            "per_hour_measured_over": "the last 15 minutes, on the quarter hour",
            "last_hour": (
                {
                    "processor_seconds": round(self.last_hour[0], 3),
                    "from_utc": self.last_hour[1].isoformat(),
                    "to_utc": self.last_hour[2].isoformat(),
                }
                if self.last_hour is not None
                else None
            ),
        }

    # ------------------------------------------------------ the database

    def restore(self, day: DayRecord | None, stalls: list[StoredStall]) -> None:
        """Take today's record back from the database before monitoring
        starts, so the sensors carry on where they were (rule STOR-08)."""
        self._start_today_if_new_day()
        if day is not None:
            if len(day.lateness) == len(self.today.ranges):
                self.today.ranges = list(day.lateness)
            self.today.checks = day.checks
            self.today.stalls = day.stalls
            self.today.start_up_stalls = day.start_up_stalls
            self.today.worst_seconds = day.worst_seconds
            self._today_processor_base = day.processor_seconds
        restored = [Stall.from_stored(stored) for stored in stalls]
        self.today_stalls = restored[-STALLS_HELD_PER_DAY:]
        self.last_stall = next((stall for stall in reversed(restored) if not stall.during_start_up), None)

    def _day_record(self) -> DayRecord:
        """Today's record as it stands, for the database."""
        day = self.today_date or dt_util.now().date()
        processor = self._today_processor_base + self.own_processor_seconds() - self._today_processor_mark
        return DayRecord(day.isoformat(), self.today.checks, list(self.today.ranges), processor)

    @callback
    def _save_due(self, now: datetime | None = None) -> None:
        """Each Storage Write Interval: write if there are new stalls; a
        quiet house waits for the hour (rule STOR-05)."""
        if self._unwritten_stalls or self._unwritten_days or self.automations.unwritten or self.budget.unwritten:
            self._write_soon()

    @callback
    def _write_soon(self) -> None:
        if self.database is not None:
            self.hass.async_create_task(self.async_write(), eager_start=False)

    @callback
    def mark_changed(self) -> None:
        """Move the change marker and tell every open dashboard, at most
        once a second, so a burst of stalls is one message (rule DASH-10)."""
        self.change_marker += 1
        if self._change_handle is None:
            self._change_handle = self.hass.loop.call_later(CHANGE_COALESCE_SECONDS, self._send_change)

    @callback
    def _send_change(self) -> None:
        self._change_handle = None
        for listener in list(self._change_listeners):
            listener(self.change_marker)

    @callback
    def stop_changes(self) -> None:
        """At unload: nothing left waiting to send."""
        if self._change_handle is not None:
            self._change_handle.cancel()
            self._change_handle = None
        self._change_listeners.clear()

    @callback
    def async_subscribe_changes(self, listener: Callable[[int], None]) -> Callable[[], None]:
        """Call `listener` with the marker whenever it moves; the returned
        callable stops it."""
        self._change_listeners.append(listener)

        @callback
        def _stop() -> None:
            if listener in self._change_listeners:
                self._change_listeners.remove(listener)

        return _stop

    async def async_period_record(self, since: datetime, until: datetime) -> PeriodRecord:
        """A period as the dashboard needs it, oldest first: the stalls,
        the runs a stall touched, and what happened from `since` to
        `until` (rules DASH-02, DASH-09). Those written are read in a
        worker thread, then those not yet written are added. The list
        held in memory stops at the day's limit (rule LOOP-07); the file
        does not. Read while no write is under way, so nothing is missed
        or counted twice."""
        def inside(at: datetime) -> bool:
            return since <= at <= until

        if self.database is None or not self.database.is_open:
            return PeriodRecord([s.stored() for s in self.today_stalls if inside(s.ended)], [], [])
        async with self._write_lock:
            record = await self.database.async_load_period(since, until)
            record.stalls += [s.stored() for s in self._unwritten_stalls if inside(s.ended)]
            record.runs += [
                run_span(run.name, run.started, run.trigger_seconds, run.conditions_seconds, run.actions_seconds,
                         [*run.delayed_by, *run.delaying], run.entity_id, run.trigger, run.held)
                for run in self.automations.unwritten
                if run.stalled and run.called_by is None and inside(run.started)
            ]
            record.happenings += [h for h in self.happenings.unwritten if inside(h.at)]
            record.timing_paused = record.timing_paused or any(
                step.automations == AUTOMATIONS_PAUSED and inside(step.at)
                for step in [*self.budget.unwritten, *self.budget.steps_today]
            ) or (self.automations.mode == AUTOMATIONS_PAUSED and until >= dt_util.utcnow() - timedelta(minutes=1))
            return record

    async def async_with_period_runs(
        self, since: datetime, until: datetime, use: Callable[[list[AutomationRun]], T]
    ) -> T:
        """Every run that started in a period, those another run called
        included, oldest first, those written then those not yet, handed to
        `use` in a worker thread: thousands of runs are never held on the
        event loop (rule DASH-17)."""
        def inside(at: datetime) -> bool:
            return since <= at <= until

        unwritten = [run for run in self.automations.unwritten if inside(run.started)]
        if self.database is None or not self.database.is_open:
            return await self.hass.async_add_executor_job(use, unwritten)
        async with self._write_lock:
            return await self.database.async_with_runs(since, until, unwritten, use)

    async def async_with_period_answers(
        self, since: datetime, until: datetime, use: Callable[[list[Answer]], T]
    ) -> T:
        """Every answer to a command sent in a period, oldest first, those
        written then those not yet, handed to `use` in a worker thread
        (rule DASH-20)."""
        low, high = dt_util.as_utc(since), dt_util.as_utc(until)
        unwritten = [a for a in self.responses.unwritten if low <= datetime.fromisoformat(a.sent_utc) <= high]
        if self.database is None or not self.database.is_open:
            return await self.hass.async_add_executor_job(use, unwritten)
        async with self._write_lock:
            return await self.database.async_with_answers(since, until, unwritten, use)

    async def async_with_period_commands(
        self, since: datetime, until: datetime, use: Callable[[list[KeptCommand], list[Answer]], T]
    ) -> T:
        """Every command sent in a period and every answer to one, oldest
        first, those written then those not yet, handed to `use` in a
        worker thread (rules LOOP-19, DASH-20)."""
        low, high = dt_util.as_utc(since), dt_util.as_utc(until)

        def inside(sent_utc: str) -> bool:
            return low <= datetime.fromisoformat(sent_utc) <= high

        commands = [c for c in self.commands.unwritten if inside(c.sent_utc)]
        answers = [a for a in self.responses.unwritten if inside(a.sent_utc)]
        if self.database is None or not self.database.is_open:
            return await self.hass.async_add_executor_job(use, commands, answers)
        async with self._write_lock:
            return await self.database.async_with_commands(since, until, commands, answers, use)

    async def async_period_answer_days(self, first: date, last: date) -> list[ResponseDay]:
        """Each integration's answers for each day from `first` to `last`.
        The days still held here are the most complete, so they replace
        the file's copy of the same day (rule DASH-20)."""
        held = {
            (day.local_date, day.integration): day
            for day in self.responses.snapshot()
            if first.isoformat() <= day.local_date <= last.isoformat()
        }
        written: list[ResponseDay] = []
        if self.database is not None and self.database.is_open:
            async with self._write_lock:
                written = await self.database.async_load_answer_days_between(first, last)
        return [*(day for day in written if (day.local_date, day.integration) not in held), *held.values()]

    async def async_period_steps(self, since: datetime, until: datetime) -> list[BudgetStep]:
        """The budget's steps in a period, oldest first (rule DASH-18)."""
        def inside(at: datetime) -> bool:
            return since <= at <= until

        if self.database is None or not self.database.is_open:
            return [step for step in self.budget.steps_today if inside(step.at)]
        async with self._write_lock:
            written = await self.database.async_load_steps(since, until)
            return [*written, *(step for step in self.budget.unwritten if inside(step.at))]

    async def async_find_stall(self, ended: datetime) -> StoredStall | None:
        """The stall that ended at a moment, with where Home Assistant
        was held: one not yet written first, then the file (rule DASH-18)."""
        held = [*self._unwritten_stalls, *self.today_stalls]
        if held:
            closest = min(held, key=lambda stall: abs((stall.ended - ended).total_seconds()))
            if abs((closest.ended - ended).total_seconds()) < SAME_STALL_SECONDS:
                return closest.stored()
        if self.database is None or not self.database.is_open:
            return None
        async with self._write_lock:
            return await self.database.async_find_stall(ended)

    async def async_today_record(self) -> PeriodRecord:
        """Today, from local midnight until now (rule EVT-02)."""
        now = dt_util.utcnow()
        midnight = dt_util.start_of_local_day()
        return await self.async_period_record(dt_util.as_utc(midnight), now)

    async def async_write(self) -> None:
        """Write the stalls not yet written and today's record, in one
        batch, off the event loop. Left for later when a backup is
        running (rules STOR-05, STOR-07)."""
        database = self.database
        if database is None or self.today_date is None:
            return
        # One write at a time, so no stall is written twice.
        async with self._write_lock:
            stalls = list(self._unwritten_stalls)
            days = [*self._unwritten_days, self._day_record()]
            runs = list(self.automations.unwritten)
            steps = list(self.budget.unwritten)
            happenings = list(self.happenings.unwritten)
            update_days = self.updates.snapshot()
            finished = len(self.updates.finished)
            answers = list(self.responses.unwritten)
            answer_days = self.responses.snapshot()
            answers_finished = len(self.responses.finished)
            commands = list(self.commands.unwritten)
            command_steps = list(self.commands.step_updates)
            written = await database.async_write(
                Batch(
                    [stall.stored() for stall in stalls], days, runs, steps, happenings, update_days,
                    answers, answer_days, commands, device_states=self.device_states.dumps(),
                    command_steps=command_steps,
                )
            )
            if written:
                self.updates.written(finished)
                self.responses.written(answers_finished, len(answers))
                self.commands.written(len(commands), len(command_steps))
                del self.happenings.unwritten[: len(happenings)]
                del self.budget.unwritten[: len(steps)]
                del self._unwritten_stalls[: len(stalls)]
                del self._unwritten_days[: len(days) - 1]
                del self.automations.unwritten[: len(runs)]


def _seconds(milliseconds: str) -> float | None:
    """A time a happening's detail carries in milliseconds, in seconds,
    or None where it is blank."""
    return int(milliseconds) / 1000 if milliseconds else None
