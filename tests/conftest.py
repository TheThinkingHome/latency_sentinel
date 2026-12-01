# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/conftest.py, Version: 0.0.1 (2026-12-01)

"""Shared test fixtures: a failure on any deprecation Home Assistant
reports, and Latency Sentinel loaded with quick checks
(rules REL-03, CODE-08)."""

import logging

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.latency_sentinel import loop_watch
from custom_components.latency_sentinel.const import DOMAIN, NAME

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
    if entry.state.recoverable:
        await hass.config_entries.async_unload(entry.entry_id)
