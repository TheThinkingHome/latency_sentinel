# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/conftest.py, Version: 0.1.0 (2026-12-24)

"""Shared test fixtures: a failure on any deprecation Home Assistant
reports, and Latency Sentinel loaded with quick checks
(rules REL-03, CODE-08)."""

import logging

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

import threading

from custom_components.latency_sentinel import loop_watch
from custom_components.latency_sentinel.const import DOMAIN, NAME
from custom_components.latency_sentinel.watchdog import LOOK_SECONDS, THREAD_NAME, Watchdog

# Checks twenty times a second in tests, so a test about the schedule
# runs in a fraction of a second; the code under test is the same.
QUICK_INTERVAL_SECONDS = 0.05

# Home Assistant logs this when a custom integration uses something it
# has deprecated. Any such line fails the test that caused it, because
# a deprecation nobody sees reaches users first (rule REL-03).
DEPRECATION_PREFIX = "Detected that custom integration 'latency_sentinel'"

# Deprecations already known and scheduled, each matched by every
# fragment it lists so a second use of the same API elsewhere is still
# caught. Remove an entry in the release that fixes it.
KNOWN_DEPRECATIONS: tuple[tuple[str, ...], ...] = ()


def deprecation_findings(
    messages: list[str],
    known: tuple[tuple[str, ...], ...] = KNOWN_DEPRECATIONS,
) -> list[str]:
    """Return the deprecation warnings about this integration not yet known."""
    return [
        message for message in messages
        if message.startswith(DEPRECATION_PREFIX)
        and not any(
            all(fragment in message for fragment in fragments)
            for fragments in known
        )
    ]


class FrameLog(logging.Handler):
    """Collect what Home Assistant's frame helper logs during one test.

    A handler of its own rather than `caplog`, which tests clear and
    re-level for their own purposes and which would then hide a
    finding.
    """

    LOGGER = "homeassistant.helpers.frame"

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())

    def __enter__(self) -> "FrameLog":
        logging.getLogger(self.LOGGER).addHandler(self)
        return self

    def __exit__(self, *exc) -> None:
        logging.getLogger(self.LOGGER).removeHandler(self)


@pytest.fixture(autouse=True)
def no_new_deprecations():
    """Fail any test during which this integration used a deprecated API."""
    with FrameLog() as frame_log:
        yield frame_log
    found = deprecation_findings(frame_log.messages)
    if found:
        pytest.fail(
            "Home Assistant reported a deprecated use:\n" + "\n".join(found),
            pytrace=False,
        )


@pytest.fixture
def quick_checks(monkeypatch):
    """Make each check due every 50 ms instead of every second."""
    monkeypatch.setattr(loop_watch, "CHECK_INTERVAL_SECONDS", QUICK_INTERVAL_SECONDS)


@pytest.fixture
async def loaded_entry(hass: HomeAssistant, quick_checks) -> MockConfigEntry:
    """Latency Sentinel set up and monitoring, with quick checks."""
    entry = MockConfigEntry(domain=DOMAIN, title=NAME)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    yield entry
    if hass.config_entries.async_get_entry(entry.entry_id) and entry.state.recoverable:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.fixture
def nothing_written(loaded_entry, monkeypatch) -> None:
    """Nothing written to the file by the clock during a test that reads
    what is waiting to be written: on the hour and at midnight Latency
    Sentinel writes all of it (rule STOR-05), and a test running then
    would find none left."""
    async def _nothing() -> None:
        """Written another time."""

    monkeypatch.setattr(loaded_entry.runtime_data, "async_write", _nothing)


@pytest.fixture
def only_told_stalls(monkeypatch) -> None:
    """Only the stalls a test tells Latency Sentinel of: the watchdog
    keeps looking, but reports none. A busy machine holds the loop now
    and then for a tenth of a second or more, a stall of its own that
    would be counted beside the test's. A test about the watchdog must
    not use this (rule CODE-08)."""
    for report in ("_report", "_report_held", "_report_piled", "_report_workers"):
        monkeypatch.setattr(Watchdog, report, lambda *_args, **_kwargs: True)


def watchdog_threads() -> list[threading.Thread]:
    """The watchdog threads alive in this process."""
    return [thread for thread in threading.enumerate() if thread.name == THREAD_NAME]


@pytest.fixture(autouse=True)
async def no_watchdog_left_behind(request):
    """Unload Latency Sentinel and let its watchdog end before the
    harness checks that no test left a thread running.

    The watchdog ends at its next look after being told to stop
    (rule LOOP-06); Home Assistant never waits for it, but a test must,
    or the harness would see it still alive.
    """
    yield
    if "hass" not in request.fixturenames:
        return
    hass = request.getfixturevalue("hass")
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state.recoverable:
            await hass.config_entries.async_unload(entry.entry_id)
    for thread in watchdog_threads():
        thread.join(LOOK_SECONDS * 5)


@pytest.fixture(autouse=True)
def config_folder_of_its_own(request, tmp_path):
    """Give each test that uses Home Assistant a config folder of its
    own, so the database is written there, never into the harness."""
    if "hass" in request.fixturenames:
        request.getfixturevalue("hass").config.config_dir = str(tmp_path)
    yield


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "real_frontend: set up Home Assistant's real frontend and panel_custom"
    )


@pytest.fixture(autouse=True)
def frontend_loaded(request):
    """Count the frontend and panel_custom as set up, as every Home
    Assistant has them, unless a test asks for the real ones.

    Latency Sentinel names both as dependencies (rule DASH-01). Setting
    up the real frontend for each setup in the suite makes it much
    slower, and the dashboard's registration needs only the panel
    table, which this leaves as Home Assistant keeps it. A test marked
    `real_frontend` sets both up for real.
    """
    if request.node.get_closest_marker("real_frontend") is not None:
        yield
        return
    hass = request.getfixturevalue("hass") if "hass" in request.fixturenames else None
    if hass is not None:
        hass.config.components.update({"frontend", "panel_custom"})
    yield
