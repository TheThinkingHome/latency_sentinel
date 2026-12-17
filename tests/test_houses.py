# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_houses.py, Version: 0.0.8 (2026-12-17)

"""Real houses' recordings, anonymized, read through the dashboard and
the diagnostics download as a house would read them (rule CODE-16)."""

from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.latency_sentinel.const import DOMAIN, NAME
from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics

from .test_dashboard import _period

HOUSES = Path(__file__).parent / "houses"
TIME_ZONES = {"reference": "America/Guayaquil", "second": "Europe/London", "third": "America/Vancouver"}


def _last_moment(database: Path) -> tuple[datetime, list[str], int, int]:
    """When the house's recording ends: its last save, or its last stall."""
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        saved = connection.execute("SELECT value FROM meta WHERE key = 'last_saved_utc'").fetchone()
        last = saved[0] if saved else connection.execute("SELECT MAX(ended_utc) FROM stalls").fetchone()[0]
        dates = [row[0] for row in connection.execute("SELECT DISTINCT local_date FROM stalls")]
        stalls = connection.execute("SELECT COUNT(*) FROM stalls").fetchone()[0]
        collections = connection.execute("SELECT COUNT(*) FROM stalls WHERE integration = 'python'").fetchone()[0]
    finally:
        connection.close()
    return datetime.fromisoformat(last), dates, stalls, collections


@pytest.mark.parametrize("house", sorted(TIME_ZONES))
async def test_a_real_house_reads_back_whole(hass: HomeAssistant, hass_ws_client, freezer, house: str) -> None:
    """Each house sets up on its own recording, lists each of its stalls
    under a named cause, says garbage collection once, never blames
    Latency Sentinel, and gives its diagnostics download."""
    recording = HOUSES / house / "latency_sentinel.db"
    last, dates, stalls, collections = _last_moment(recording)
    assert stalls and collections
    # Signed in before the clock goes back, so the sign-in is still good.
    client = await hass_ws_client(hass)
    freezer.move_to(last)
    await hass.config.async_update(time_zone=TIME_ZONES[house])
    target = Path(hass.config.path("latency_sentinel", "latency_sentinel.db"))
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(recording, target)
    entry = MockConfigEntry(domain=DOMAIN, title=NAME)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    reply = await _period(client, "last_14_days")
    assert reply["success"], reply
    rows = reply["result"]["list"]
    assert len(rows) == stalls
    assert {row["cause"] for row in rows}.isdisjoint({"", None, "Latency Sentinel"})
    said = [row for row in rows if row["cause"] == "Python, garbage collection"]
    assert len(said) == collections
    assert {(row["library"], row["why"]) for row in said} == {(None, None)}
    for day in dates:
        reply = await _period(client, "day", day)
        assert reply["success"], reply

    await client.send_json_auto_id({"type": "latency_sentinel/automations", "period": "last_14_days"})
    assert (await client.receive_json())["success"]

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["database"]["stalls_kept"] == stalls
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
