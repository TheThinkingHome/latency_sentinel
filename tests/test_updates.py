# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_updates.py, Version: 0.0.6 (2026-12-10)

"""Integrations' updates that are slow or fail: timed in both places Home
Assistant runs them, told once when they start and once when they are
well again, counted for the day, and never in the way of an update
(rule LOOP-15)."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from types import SimpleNamespace

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from custom_components.latency_sentinel import updates
from custom_components.latency_sentinel.database import Batch
from custom_components.latency_sentinel.figures import _update_words

ORIGINAL_REFRESH = DataUpdateCoordinator.__dict__["_async_refresh"]
ORIGINAL_ENTITY_UPDATE = Entity.__dict__["async_device_update"]


def _told(loaded_entry) -> list[tuple[str, str, str]]:
    return [(h.kind, h.subject, h.detail) for h in loaded_entry.runtime_data.happenings.unwritten if h.kind in updates.KINDS]


class _Fetcher:
    """What a fetcher does next: wait so long, then give data or fail."""

    def __init__(self) -> None:
        self.wait = 0.0
        self.fail: Exception | None = None

    async def fetch(self) -> int:
        await asyncio.sleep(self.wait)
        if self.fail is not None:
            raise self.fail
        return 1


def _coordinator(hass: HomeAssistant, fetcher: _Fetcher, interval: float | None) -> DataUpdateCoordinator:
    return DataUpdateCoordinator(
        hass, logging.getLogger("test"), config_entry=None, name="Test fetcher",
        update_method=fetcher.fetch, update_interval=timedelta(seconds=interval) if interval else None,
    )


async def test_both_places_are_timed_while_monitoring_and_given_back_after(hass: HomeAssistant, loaded_entry) -> None:
    watch = loaded_entry.runtime_data
    assert watch.updates.fetchers and watch.updates.entities
    assert DataUpdateCoordinator.__dict__["_async_refresh"] is not ORIGINAL_REFRESH
    assert Entity.__dict__["async_device_update"] is not ORIGINAL_ENTITY_UPDATE
    watch.stop()
    assert DataUpdateCoordinator.__dict__["_async_refresh"] is ORIGINAL_REFRESH
    assert Entity.__dict__["async_device_update"] is ORIGINAL_ENTITY_UPDATE
    watch.start()
    await hass.config_entries.async_unload(loaded_entry.entry_id)
    assert DataUpdateCoordinator.__dict__["_async_refresh"] is ORIGINAL_REFRESH
    assert Entity.__dict__["async_device_update"] is ORIGINAL_ENTITY_UPDATE


async def test_a_failing_fetcher_is_told_once_and_again_when_it_works(hass: HomeAssistant, loaded_entry) -> None:
    fetcher = _Fetcher()
    coordinator = _coordinator(hass, fetcher, 60)
    fetcher.fail = UpdateFailed("no answer")
    await coordinator.async_refresh()
    fetcher.fail = TimeoutError()
    await coordinator.async_refresh()
    await coordinator.async_refresh()
    fetcher.fail = None
    await coordinator.async_refresh()
    told = _told(loaded_entry)
    assert [kind for kind, _, _ in told] == [updates.FAILING, updates.WORKING], told
    assert told[0][2] == "|failed"
    assert told[1][2].startswith("|3|")
    day = loaded_entry.runtime_data.updates.today["unknown"]
    assert (day.updates, day.failures) == (4, 3)


async def test_a_timed_out_fetch_is_told_as_one(hass: HomeAssistant, loaded_entry) -> None:
    fetcher = _Fetcher()
    fetcher.fail = TimeoutError()
    await _coordinator(hass, fetcher, 60).async_refresh()
    assert _told(loaded_entry)[0][2] == "|timed_out"


async def test_a_fetch_longer_than_its_interval_is_slow_until_it_is_not(hass: HomeAssistant, loaded_entry) -> None:
    fetcher = _Fetcher()
    coordinator = _coordinator(hass, fetcher, 0.1)
    fetcher.wait = 0.15
    for _ in range(3):
        await coordinator.async_refresh()
    fetcher.wait = 0.0
    await coordinator.async_refresh()
    await coordinator.async_shutdown()
    told = _told(loaded_entry)
    assert [kind for kind, _, _ in told] == [updates.SLOW, updates.USUAL_PACE], told
    _, took_ms, interval_ms, usual = told[0][2].split("|")
    assert 150 <= int(took_ms) < 400 and interval_ms == "100" and usual == ""
    assert told[1][2].split("|")[1] == "3"
    assert loaded_entry.runtime_data.updates.today["unknown"].slow == 3


async def test_a_fetch_within_its_interval_and_under_ten_seconds_is_not_slow(hass: HomeAssistant, loaded_entry) -> None:
    fetcher = _Fetcher()
    fetcher.wait = 0.1
    coordinator = _coordinator(hass, fetcher, None)
    for _ in range(3):
        await coordinator.async_refresh()
    assert _told(loaded_entry) == []


async def test_the_usual_time_is_the_middle_of_the_last_thirty_once_ten() -> None:
    told: list = []
    watch = updates.UpdateWatch(lambda *line: told.append(line))
    source = updates._Source("hue", "")
    for seconds in range(1, 10):
        watch._judge(source, seconds / 100, None, 60)
    assert source.usual is None
    watch._judge(source, 0.10, None, 60)
    assert source.usual == pytest.approx(0.055)
    for _ in range(40):
        watch._judge(source, 0.5, None, 60)
    assert source.usual == 0.5
    watch._judge(source, 61, None, 60)
    assert told[-1][2].endswith("|61000|60000|500")


async def test_a_first_fetch_while_its_integration_sets_up_is_not_counted(hass: HomeAssistant, loaded_entry) -> None:
    fetcher = _Fetcher()
    fetcher.fail = UpdateFailed("not yet")
    coordinator = _coordinator(hass, fetcher, 60)
    await coordinator._async_refresh(log_failures=False, raise_on_entry_error=True)
    assert _told(loaded_entry) == [] and "unknown" not in loaded_entry.runtime_data.updates.today


class _Polled(Entity):
    should_poll = True

    def __init__(self, fail: bool) -> None:
        self.fail = fail
        self.entity_id = "switch.bath_main_lights"

    async def async_update(self) -> None:
        if self.fail:
            raise ConnectionError("no answer")


async def test_a_polled_entity_failing_is_named_and_its_error_still_reaches_home_assistant(
    hass: HomeAssistant, loaded_entry
) -> None:
    entity = _Polled(fail=True)
    entity.hass = hass
    entity.platform = SimpleNamespace(platform_name="tplink", scan_interval=timedelta(seconds=30))
    for _ in range(2):
        with pytest.raises(ConnectionError):
            await entity.async_device_update(warning=False)
    entity.fail = False
    await entity.async_device_update(warning=False)
    told = _told(loaded_entry)
    assert told[0] == (updates.FAILING, "tplink", "switch.bath_main_lights|failed")
    assert told[1][0] == updates.WORKING and told[1][2].startswith("switch.bath_main_lights|2|")


async def test_an_entity_that_is_not_polled_is_not_timed(hass: HomeAssistant, loaded_entry) -> None:
    entity = _Polled(fail=True)
    entity.should_poll = False
    entity.hass = hass
    with pytest.raises(ConnectionError):
        await entity.async_device_update(warning=False)
    assert _told(loaded_entry) == []


async def test_a_fault_in_the_stopwatch_never_stops_an_update(hass: HomeAssistant, loaded_entry, monkeypatch) -> None:
    def broken(*args, **kwargs):
        raise RuntimeError("bookkeeping fault")

    monkeypatch.setattr(loaded_entry.runtime_data.updates, "_judge", broken)
    fetcher = _Fetcher()
    coordinator = _coordinator(hass, fetcher, 60)
    await coordinator.async_refresh()
    assert coordinator.last_update_success and coordinator.data == 1
    entity = _Polled(fail=False)
    entity.hass = hass
    await entity.async_device_update(warning=False)


async def test_a_place_not_as_expected_is_left_alone_and_said_once(
    hass: HomeAssistant, loaded_entry, monkeypatch, caplog
) -> None:
    watch = loaded_entry.runtime_data
    watch.stop()
    monkeypatch.setattr(updates, "FETCHER_PLACE", ("homeassistant.helpers.update_coordinator", "DataUpdateCoordinator", "_gone"))
    watch.start()
    watch.stop()
    watch.start()
    assert not watch.updates.fetchers and watch.updates.entities
    said = [r for r in caplog.records if "could not time DataUpdateCoordinator._gone" in r.getMessage()]
    assert len(said) == 1 and "/issues" in said[0].getMessage()
    assert DataUpdateCoordinator.__dict__["_async_refresh"] is ORIGINAL_REFRESH


async def test_the_days_counts_are_written_and_read_back(hass: HomeAssistant, loaded_entry) -> None:
    fetcher = _Fetcher()
    coordinator = _coordinator(hass, fetcher, 60)
    await coordinator.async_refresh()
    fetcher.fail = UpdateFailed("no")
    await coordinator.async_refresh()
    watch = loaded_entry.runtime_data
    await watch.async_write()
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    (day,) = await watch.database.async_load_update_days(dt_util.now().date())
    assert (day.integration, day.updates, day.failures) == ("unknown", 2, 1)
    assert Batch().update_days == []


async def test_the_diagnostics_carry_todays_updates(hass: HomeAssistant, loaded_entry) -> None:
    from custom_components.latency_sentinel.diagnostics import async_get_config_entry_diagnostics  # noqa: PLC0415

    await _coordinator(hass, _Fetcher(), 60).async_refresh()
    data = (await async_get_config_entry_diagnostics(hass, loaded_entry))["updates_today"]
    assert data["timing_fetchers"] and data["timing_polled_entities"]
    assert data["integrations"]["unknown"]["updates"] == 1


def test_updates_are_told_in_plain_words() -> None:
    assert _update_words(updates.FAILING, "TP-Link", "switch.bath_main_lights|failed") == (
        "TP-Link could not update switch.bath_main_lights"
    )
    assert _update_words(updates.FAILING, "Fully Kiosk Browser", "|timed_out") == (
        "Fully Kiosk Browser timed out fetching its data"
    )
    assert _update_words(updates.WORKING, "TP-Link", "switch.bath_main_lights|144|85800000") == (
        "TP-Link updating switch.bath_main_lights again, after 144 failures over 23 h 50 min"
    )
    assert _update_words(updates.WORKING, "Met", "|1|62000") == "Met fetching its data again, after 1 failure over 1 min 2 s"
    assert _update_words(updates.SLOW, "Hue", "|12400|10000|800") == (
        "Hue took 12.4 s to fetch its data, longer than its 10 s interval (usual 0.80 s)"
    )
    assert _update_words(updates.SLOW, "Hue", "light.porch|10200|30000|") == "Hue took 10.2 s to update light.porch"
    assert _update_words(updates.USUAL_PACE, "Hue", "|5|14200") == (
        "Hue fetching its data at its usual pace again, after 5 slow updates, the longest 14.2 s"
    )
    assert _update_words(updates.SLOW, "Hue", "broken") == "Hue updates"


async def test_a_fetcher_is_named_for_its_entrys_integration(hass: HomeAssistant, loaded_entry) -> None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: PLC0415

    entry = MockConfigEntry(domain="hue")
    entry.add_to_hass(hass)
    fetcher = _Fetcher()
    fetcher.fail = UpdateFailed("no")
    coordinator = DataUpdateCoordinator(
        hass, logging.getLogger("test"), config_entry=entry, name="Hue bridge at a private address",
        update_method=fetcher.fetch, update_interval=timedelta(seconds=60),
    )
    await coordinator.async_refresh()
    # The integration, never the fetcher's own name: it can hold an address.
    assert _told(loaded_entry) == [(updates.FAILING, "hue", "|failed")]


async def test_yesterdays_counts_are_written_after_midnight(hass: HomeAssistant, loaded_entry) -> None:
    from datetime import date  # noqa: PLC0415

    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    watch = loaded_entry.runtime_data
    yesterday = (dt_util.now().date() - timedelta(days=1)).isoformat()
    watch.updates.today_date = yesterday
    watch.updates.today = {"met": updates.UpdateDay(yesterday, "met", 10, 1, 0, 0.5, 2.0, 0.2)}
    watch.updates.new_day()
    assert watch.updates.today == {} and len(watch.updates.finished) == 1
    await watch.async_write()
    assert watch.updates.finished == []
    (day,) = await watch.database.async_load_update_days(date.fromisoformat(yesterday))
    assert (day.integration, day.updates, day.failures, day.usual_seconds) == ("met", 10, 1, 0.2)


def test_an_update_inside_its_interval_is_not_slow_however_long() -> None:
    """Ping on a real house: every 30 s, usually 9.3 s, 11 to 19 s when a
    host does not answer. Its data never fell behind its interval, so it
    is never slow (rule LOOP-15)."""
    told: list = []
    watch = updates.UpdateWatch(lambda *line: told.append(line))
    source = updates._Source("ping", "")
    for seconds in (9.3, 19.0, 9.3, 11.4, 9.3, 29.9):
        watch._judge(source, seconds, None, 30)
    assert told == [] and watch.today["ping"].slow == 0
    watch._judge(source, 36.9, None, 30)
    assert [line[0] for line in told] == [updates.SLOW]


def test_an_update_with_no_interval_is_slow_from_ten_seconds() -> None:
    told: list = []
    watch = updates.UpdateWatch(lambda *line: told.append(line))
    source = updates._Source("hue", "light.porch")
    watch._judge(source, 9.9, None, None)
    assert told == []
    watch._judge(source, 10.0, None, None)
    assert [line[0] for line in told] == [updates.SLOW]
