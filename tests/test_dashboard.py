# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_dashboard.py, Version: 1.5.1 (2026-12-29)

"""The dashboard: its sidebar entry, admins only, the file behind it,
and the figures its Today view is given (rules DASH-01 to DASH-05)."""

from __future__ import annotations

import asyncio
import hashlib
import shutil
import subprocess  # nosec B404 - runs the page's own code with Node.js
from datetime import timedelta
import json
from pathlib import Path

import pytest
from homeassistant.core import CoreState, HomeAssistant

from custom_components.latency_sentinel import alerts, figures
from custom_components.latency_sentinel.cause import UNKNOWN, Cause, memory_cleared, mostly_collection

# These tests say which stalls there were; the machine adds none of its own.
pytestmark = pytest.mark.usefixtures("only_told_stalls")

MODULE = Path(__file__).parent.parent / "custom_components" / "latency_sentinel" / "frontend" / "panel.js"
MANIFEST_VERSION = json.loads((MODULE.parent.parent / "manifest.json").read_text())["version"]
DIGEST = hashlib.sha256(MODULE.read_bytes()).hexdigest()[:12]
HUE = Cause("hue", "aiohue", ("hue/light.py:10 update",), 3)




def _panel(hass: HomeAssistant):
    return hass.data.get("frontend_panels", {}).get("latency-sentinel")


def _expanded(reply: dict) -> dict:
    """A period's reply with its rows written out by name, as the page
    reads them (rule DASH-09)."""
    if reply.get("success") and "rows" in reply["result"]:
        result = reply["result"]
        result["list"] = [
            {
                "ended": row[0],
                "seconds": row[1],
                "during_start_up": bool(row[2]),
                "cause": result["causes"][row[3]]["name"],
                "kind": result["causes"][row[3]]["kind"],
                "library": result["libraries"][row[4]] if row[4] >= 0 else None,
                "automations": [result["automations"][i] for i in row[5]],
                "doing": result["doings"][row[9]] if row[9] >= 0 else None,
                "working_on": result["working_on"][row[10]] if row[10] >= 0 else None,
                "why": result["whys"][row[11]] if row[11] >= 0 else None,
            }
            for row in result["rows"]
        ]
    return reply


async def _period(client, period: str = "today", day: str | None = None) -> dict:
    await client.send_json_auto_id({"type": "latency_sentinel/period", "period": period, **({"day": day} if day else {})})
    return _expanded(await client.receive_json())


async def _ask(client, kind: str) -> dict:
    await client.send_json_auto_id({"type": f"latency_sentinel/{kind}"})
    return await client.receive_json()


# ----------------------------------------------------------------- the panel

async def test_the_panel_is_registered_for_admins(hass: HomeAssistant, loaded_entry) -> None:
    panel = _panel(hass)
    assert panel is not None
    assert panel.require_admin is True
    assert panel.sidebar_title == "Latency Sentinel"
    custom = panel.config["_panel_custom"]
    assert custom["name"] == "latency-sentinel-panel"
    assert custom["embed_iframe"] is False
    assert custom["module_url"] == f"/latency_sentinel_panel/panel.{DIGEST}.js"


async def test_the_panel_leaves_with_the_integration(hass: HomeAssistant, loaded_entry) -> None:
    await hass.config_entries.async_unload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert _panel(hass) is None


async def test_a_reload_registers_it_again(hass: HomeAssistant, loaded_entry) -> None:
    await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert _panel(hass) is not None


@pytest.mark.real_frontend
async def test_the_file_is_served_at_its_address(hass: HomeAssistant, loaded_entry, hass_client) -> None:
    client = await hass_client()
    response = await client.get(f"/latency_sentinel_panel/panel.{DIGEST}.js")
    assert response.status == 200
    assert await response.read() == MODULE.read_bytes()


def test_the_page_sets_names_as_text_never_markup() -> None:
    """Names come from a person's own registry (rule DASH-04)."""
    source = MODULE.read_text()
    assert "innerHTML" not in source
    assert "insertAdjacentHTML" not in source
    assert "outerHTML" not in source


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js to run the page's own code")
def test_the_colour_bands(tmp_path) -> None:
    """Length: red from 1 s, yellow from 0.5 s. Own cost: green under 70%,
    yellow to 100%, red over (rule DASH-07). The page's own functions,
    run as they are."""
    source = MODULE.read_text()
    functions = "\n".join(
        source[source.index(f"function {name}("):source.index("\n}\n", source.index(f"function {name}(")) + 3]
        for name in ("lengthBand", "costBand")
    )
    script = tmp_path / "bands.js"
    script.write_text(
        functions
        + "console.log(JSON.stringify([[0.2, 0.49, 0.5, 0.99, 0.996, 1, 3].map(lengthBand),"
        + " [0, 69.9, 70, 100, 100.1].map(costBand)]));"
    )
    lengths, costs = json.loads(subprocess.run(["node", str(script)], capture_output=True, text=True, check=True).stdout)
    # 0.996 s is shown as 1.00 s, so it is judged as shown.
    assert lengths == ["", "", "mid", "mid", "long", "long", "long"]
    assert costs == ["ok", "ok", "near", "near", "over"]


def test_the_page_asks_on_no_timer() -> None:
    """A page left open costs nothing between presses (rule DASH-02).
    One timer clears the bar's note, asking Home Assistant nothing (rule
    DASH-12); one keeps the announcement settings a moment after the
    user's last change, and only then (rule NOTE-02); the last is live's,
    set only while live and only once the server has said something new
    (rule DASH-10)."""
    source = MODULE.read_text()
    assert "setInterval" not in source
    timers = [line.strip() for line in source.splitlines() if "setTimeout(" in line]
    assert timers == [
        'this._noteTimer = setTimeout(() => { this._moreNote.textContent = ""; }, NOTE_SECONDS * 1000);',
        "this._annTimer = setTimeout(() => this._saveAnnouncements(), ANNOUNCE_SAVE_MS);",
        "this._liveTimer = setTimeout(async () => {",
    ]


# ---------------------------------------------------------------- the commands

async def test_status_names_the_version_and_the_file_served(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    reply = await _ask(await hass_ws_client(hass), "status")
    assert reply["success"]
    result = reply["result"]
    assert result["version"] == MANIFEST_VERSION
    assert result["panel"] == DIGEST
    assert result["monitoring"] is True
    assert result["marker"] == loaded_entry.runtime_data.change_marker
    assert result["automation_timing"] == "full"
    assert result["monitoring_entity"] == "switch.latency_sentinel_monitoring"
    # The footer's release and its notes (rule DASH-12).
    assert result["release"] == {
        "words": f"Latency Sentinel {MANIFEST_VERSION}",
        "url": f"https://github.com/TheThinkingHome/latency_sentinel/releases/tag/{MANIFEST_VERSION}",
    }


def test_a_version_that_is_no_release_tag_gets_no_link() -> None:
    from custom_components.latency_sentinel.dashboard_api import release

    assert release("0.0.5-dev")["url"] is None
    assert release("0.0.5-dev")["words"] == "Latency Sentinel 0.0.5-dev"


async def test_a_renamed_switch_is_still_found(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    from homeassistant.helpers import entity_registry as er

    er.async_get(hass).async_update_entity("switch.latency_sentinel_monitoring", new_entity_id="switch.watch_it")
    await hass.async_block_till_done()
    reply = await _ask(await hass_ws_client(hass), "status")
    assert reply["result"]["monitoring_entity"] == "switch.watch_it"


async def test_automation_timing_off_with_monitoring(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.latency_sentinel_monitoring"}, blocking=True
    )
    reply = await _ask(await hass_ws_client(hass), "status")
    assert reply["result"]["automation_timing"] == "off"


async def test_a_tab_that_subscribes_hears_each_change(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """The marker and the file served now, and the marker again as it
    moves, at most once a second; Home Assistant's frontend subscribes
    again when it reconnects after a restart (rules DASH-05, DASH-10)."""
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    from custom_components.latency_sentinel import events

    watch = loaded_entry.runtime_data
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "latency_sentinel/subscribe_changes"})
    reply = await client.receive_json()
    assert reply["success"]
    first = await client.receive_json()
    assert first["event"] == {"marker": watch.change_marker, "panel": DIGEST}
    watch.record_stall(0.3, HUE)
    watch.record_stall(0.4, HUE)
    watch.happenings.note(events.RELOADED, "automation", "reload")
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
    await hass.async_block_till_done()
    moved = await client.receive_json()
    assert moved["event"]["marker"] == first["event"]["marker"] + 3
    await client.send_json_auto_id({"type": "unsubscribe_events", "subscription": reply["id"]})
    assert (await client.receive_json())["success"]
    assert watch._change_listeners == []


async def test_an_empty_day(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    reply = await _period(await hass_ws_client(hass))
    today = reply["result"]
    assert today["stalls"] == 0
    assert today["start_up_stalls"] == 0
    assert today["held_seconds"] == 0
    assert today["longest_seconds"] == 0
    assert today["list"] == []
    # Nothing measured yet: no cost is reported (rule BUD-07).
    assert today["own_seconds_per_hour"] is None
    assert today["budget_seconds_per_hour"] == 20


async def test_todays_stalls_newest_first_by_name(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    watch = loaded_entry.runtime_data
    watch.record_stall(0.31, HUE)
    watch.record_stall(0.72, memory_cleared(0.72, 2))
    watch.record_stall(0.25, UNKNOWN)
    today = (await _period(await hass_ws_client(hass)))["result"]
    assert today["stalls"] == 3
    assert today["held_seconds"] == pytest.approx(1.28)
    assert today["longest_seconds"] == pytest.approx(0.72)
    assert [row["cause"] for row in today["list"]] == [
        "Not known",
        "Python, garbage collection",
        "Philips Hue",
    ]
    assert today["list"][2]["library"] == "aiohue"
    assert today["list"][2]["seconds"] == pytest.approx(0.31)


async def test_start_up_stalls_are_counted_apart(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    watch = loaded_entry.runtime_data
    hass.set_state(CoreState.starting)
    watch.record_stall(1.5, HUE)
    hass.set_state(CoreState.running)
    watch.record_stall(0.3, HUE)
    today = (await _period(await hass_ws_client(hass)))["result"]
    assert today["stalls"] == 1
    assert today["start_up_stalls"] == 1
    assert today["held_seconds"] == pytest.approx(0.3)
    assert today["longest_seconds"] == pytest.approx(0.3)
    assert [row["during_start_up"] for row in today["list"]] == [False, True]


async def test_a_cause_that_is_no_integration_keeps_its_own_name(
    hass: HomeAssistant, loaded_entry, hass_ws_client
) -> None:
    loaded_entry.runtime_data.record_stall(0.3, Cause("not_a_real_domain", None, (), 1))
    today = (await _period(await hass_ws_client(hass)))["result"]
    assert today["list"][0]["cause"] == "not_a_real_domain"


async def test_the_list_reads_past_the_days_limit_held_in_memory(
    hass: HomeAssistant, loaded_entry, hass_ws_client, monkeypatch
) -> None:
    """Memory holds the day's newest stalls up to its limit (rule LOOP-07);
    the file holds them all, so the page counts every stall."""
    from custom_components.latency_sentinel import loop_watch

    monkeypatch.setattr(loop_watch, "STALLS_HELD_PER_DAY", 2)
    watch = loaded_entry.runtime_data
    for seconds in (0.2, 0.3, 0.4):
        watch.record_stall(seconds, HUE)
    await watch.async_write()
    watch.record_stall(0.5, HUE)
    assert [stall.seconds for stall in watch.today_stalls] == [0.4, 0.5]
    today = (await _period(await hass_ws_client(hass)))["result"]
    assert today["stalls"] == 4
    assert today["held_seconds"] == pytest.approx(1.4)
    assert [row["seconds"] for row in today["list"]] == [0.5, 0.4, 0.3, 0.2]


async def test_the_list_stops_at_the_newest(hass: HomeAssistant, loaded_entry, hass_ws_client, monkeypatch) -> None:
    from custom_components.latency_sentinel import figures

    monkeypatch.setattr(figures, "LISTED_AT_MOST", 2)
    watch = loaded_entry.runtime_data
    for seconds in (0.2, 0.3, 0.4):
        watch.record_stall(seconds, HUE)
    today = (await _period(await hass_ws_client(hass)))["result"]
    assert today["stalls"] == 3
    assert [row["seconds"] for row in today["list"]] == [0.4, 0.3]


async def test_each_stall_says_its_kind(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """The Kind chip's groups (rule DASH-06)."""
    watch = loaded_entry.runtime_data
    watch.record_stall(0.3, HUE)
    watch.record_stall(0.7, memory_cleared(0.7, 2))
    watch.record_stall(0.25, UNKNOWN)
    today = (await _period(await hass_ws_client(hass)))["result"]
    assert [row["kind"] for row in today["list"]] == ["unknown", "python", "integration"]


def _run(name: str, started, seconds: float, delayed_by: list[str]):
    from custom_components.latency_sentinel.automations import AutomationRun

    return AutomationRun(
        f"automation.{name.lower()}", name, started, 0.0, 0.0, seconds, 0.0, seconds, None, delayed_by=delayed_by
    )


async def test_a_stall_during_an_automation_names_it(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """A stall in a run's working stretch, of an integration the run
    recorded, is during that automation (rules AUTO-08, DASH-06)."""
    watch = loaded_entry.runtime_data
    watch.record_stall(0.4, HUE)
    ended = watch.today_stalls[-1].ended
    written = _run("Porch lights", ended - timedelta(seconds=2), 3.0, ["hue"])
    other_integration = _run("Garage", ended - timedelta(seconds=2), 3.0, ["zha"])
    too_early = _run("Morning", ended - timedelta(seconds=60), 3.0, ["hue"])
    watch.automations.unwritten.extend([written, other_integration, too_early])
    await watch.async_write()
    watch.automations.unwritten.append(_run("Hall", ended - timedelta(seconds=1), 2.0, ["hue"]))
    watch.record_stall(0.3, HUE)
    today = (await _period(await hass_ws_client(hass)))["result"]
    assert today["list"][1]["automations"] == ["Porch lights", "Hall"]
    assert today["automation_timing_paused"] is False


async def test_paused_automation_timing_is_said(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    from custom_components.latency_sentinel.const import AUTOMATIONS_PAUSED

    loaded_entry.runtime_data.automations.set_mode(AUTOMATIONS_PAUSED)
    today = (await _period(await hass_ws_client(hass)))["result"]
    assert today["automation_timing_paused"] is True


async def test_what_happened_is_given_in_words_newest_first(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    from custom_components.latency_sentinel import events

    log = loaded_entry.runtime_data.happenings
    log.note(events.UPDATED, "homeassistant", "2026.11.3 to 2026.12.0")
    log.note(events.RELOADED, "automation", "reload")
    log.note(events.FAILED, "not_a_real_domain", "setup_retry")
    today = (await _period(await hass_ws_client(hass)))["result"]
    assert [event["words"] for event in today["events"]] == [
        "not_a_real_domain failed to load, retrying",
        "Automation reloaded",
        "Home Assistant updated, 2026.11.3 to 2026.12.0",
    ]


async def test_a_start_is_one_line_with_the_slowest(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    from homeassistant.util import dt as dt_util

    from custom_components.latency_sentinel import events

    log = loaded_entry.runtime_data.happenings
    at = dt_util.utcnow() - timedelta(seconds=5)
    log.note(events.STARTED, at=at)
    for domain, seconds in (("zha", "6.5"), ("ping", "10.4"), ("met", "1.4"), ("reolink", "4.8"), ("esphome", "1.1")):
        log.note(events.SLOW_SET_UP, domain, seconds, at=at)
    log.note(events.LOADED, "hue", at=at + timedelta(seconds=1))
    told = (await _period(await hass_ws_client(hass)))["result"]["events"]
    assert [event["words"] for event in told] == [
        "Philips Hue loaded",
        "Home Assistant started. Slowest to set up: Ping (ICMP) 10.4 s, Zigbee Home Automation 6.5 s, "
        "Reolink 4.8 s, and 2 more",
    ]


def test_every_kind_has_words() -> None:
    from custom_components.latency_sentinel import events
    from custom_components.latency_sentinel.figures import _event_words

    for kind in events.KINDS:
        assert _event_words(kind, "Hue", "x") != kind


async def test_monitoring_off_is_said(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.latency_sentinel_monitoring"}, blocking=True
    )
    today = (await _period(await hass_ws_client(hass)))["result"]
    assert today["monitoring"] is False


async def test_the_stalls_are_read_back_after_a_restart(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    loaded_entry.runtime_data.record_stall(0.4, HUE)
    await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    today = (await _period(await hass_ws_client(hass)))["result"]
    assert today["stalls"] == 1
    assert today["list"][0]["cause"] == "Philips Hue"


@pytest.mark.parametrize(
    "kind", ["status", "period", "subscribe_changes", "automations", "stall", "devices", "device_answers"]
)
async def test_only_admins_may_ask(
    hass: HomeAssistant, loaded_entry, hass_ws_client, hass_read_only_access_token, kind: str
) -> None:
    client = await hass_ws_client(hass, hass_read_only_access_token)
    extra = {"stall": {"ended": 1}, "device_answers": {"device": "x"}}.get(kind, {})
    await client.send_json_auto_id({"type": f"latency_sentinel/{kind}", **extra})
    reply = await client.receive_json()
    assert not reply["success"]
    assert reply["error"]["code"] == "unauthorized"


async def test_not_loaded_is_said(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    client = await hass_ws_client(hass)
    await hass.config_entries.async_unload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    reply = await _period(client)
    assert reply["error"]["code"] == "not_loaded"


# ------------------------------------------------------------------ periods

def test_each_periods_window() -> None:
    """Whole local days from midnight, or the last 24 hours to the
    moment (rule DASH-09). 15:00 UTC is 10:00 in Guayaquil."""
    from datetime import date, datetime, timezone
    from zoneinfo import ZoneInfo

    from homeassistant.util import dt as dt_util

    from custom_components.latency_sentinel.figures import period_window

    zone = dt_util.get_default_time_zone()
    dt_util.set_default_time_zone(ZoneInfo("America/Guayaquil"))
    try:
        now = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
        utc = lambda *a: datetime(*a, tzinfo=timezone.utc)  # noqa: E731
        assert period_window("today", now) == (utc(2026, 12, 8, 5), now)
        assert period_window("yesterday", now) == (utc(2026, 12, 7, 5), utc(2026, 12, 8, 5))
        assert period_window("last_24_hours", now) == (utc(2026, 12, 7, 15), now)
        assert period_window("last_7_days", now) == (utc(2026, 12, 2, 5), now)
        assert period_window("last_14_days", now) == (utc(2026, 11, 25, 5), now)
        # One day, midnight to midnight, or to now when it is today (rule DASH-14).
        assert period_window("day", now, date(2026, 12, 3)) == (utc(2026, 12, 3, 5), utc(2026, 12, 4, 5))
        assert period_window("day", now, date(2026, 12, 8)) == (utc(2026, 12, 8, 5), now)
    finally:
        dt_util.set_default_time_zone(zone)


async def _stall_ago(database, hours: float, domain: str) -> None:
    from homeassistant.util import dt as dt_util

    from custom_components.latency_sentinel.database import Batch, StoredStall

    ended = dt_util.utcnow() - timedelta(hours=hours)
    day = dt_util.as_local(ended).date().isoformat()
    await database.async_write(
        Batch([StoredStall(day, ended.isoformat(), 0.3, False, "watchdog", domain, None, [], 1, 0.1)])
    )


async def test_each_period_holds_its_own_stalls(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    from homeassistant.util import dt as dt_util

    watch = loaded_entry.runtime_data
    since_midnight = (dt_util.now() - dt_util.start_of_local_day()).total_seconds() / 3600
    await _stall_ago(watch.database, 0.01, "hue")
    # Yesterday, before midnight, and within the last 24 hours whatever the
    # time the test runs.
    await _stall_ago(watch.database, since_midnight + min(1.0, (24 - since_midnight) / 2), "zha")
    await _stall_ago(watch.database, 25, "mqtt")  # more than a day ago
    await _stall_ago(watch.database, 24 * 10, "esphome")  # ten days ago
    await _stall_ago(watch.database, 24 * 20, "met")  # past every period
    client = await hass_ws_client(hass)
    seen = {}
    for period in ("today", "last_24_hours", "yesterday", "last_7_days", "last_14_days"):
        result = (await _period(client, period))["result"]
        seen[period] = sorted(row["cause"] for row in result["list"])
        assert result["period"] == period
        assert result["stalls"] == len(result["list"])
    assert "Philips Hue" in seen["today"] and "Zigbee Home Automation" not in seen["today"]
    assert "Zigbee Home Automation" in seen["yesterday"] and "Philips Hue" not in seen["yesterday"]
    assert "Zigbee Home Automation" in seen["last_24_hours"] and "MQTT" not in seen["last_24_hours"]
    assert {"Philips Hue", "Zigbee Home Automation"} <= set(seen["last_7_days"])
    assert "ESPHome" not in seen["last_7_days"] and "ESPHome" in seen["last_14_days"]
    assert "Meteorologisk institutt (Met.no)" not in seen["last_14_days"]


async def test_a_stall_not_yet_written_is_in_its_period(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    loaded_entry.runtime_data.record_stall(0.4, HUE)
    client = await hass_ws_client(hass)
    for period in ("today", "last_24_hours", "last_14_days"):
        assert len((await _period(client, period))["result"]["list"]) == 1
    assert (await _period(client, "yesterday"))["result"]["list"] == []


async def test_paused_timing_in_the_period_is_said(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    from homeassistant.util import dt as dt_util

    from custom_components.latency_sentinel.budget import BudgetStep
    from custom_components.latency_sentinel.const import AUTOMATIONS_PAUSED
    from custom_components.latency_sentinel.database import Batch

    at = dt_util.utcnow() - timedelta(days=3)
    step = BudgetStep(at, "over", 2, 0.1, AUTOMATIONS_PAUSED, 30.0, 150.0)
    await loaded_entry.runtime_data.database.async_write(Batch(steps=[step]))
    client = await hass_ws_client(hass)
    assert (await _period(client, "last_7_days"))["result"]["automation_timing_paused"] is True
    assert (await _period(client, "today"))["result"]["automation_timing_paused"] is False


async def test_an_unknown_period_is_refused(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    reply = await _period(await hass_ws_client(hass), "last_year")
    assert not reply["success"]
    assert reply["error"]["code"] == "invalid_format"


async def test_each_causes_share(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Stalls, time held up, longest and typical for each cause, largest
    share first; those while starting counted apart (rule DASH-13)."""
    watch = loaded_entry.runtime_data
    for seconds in (0.3, 0.4, 0.5):
        watch.record_stall(seconds, HUE)
    watch.record_stall(1.2, memory_cleared(1.2, 2))
    hass.set_state(CoreState.starting)
    watch.record_stall(0.9, HUE)
    hass.set_state(CoreState.running)
    result = (await _period(await hass_ws_client(hass)))["result"]
    shares = [{**row, "cause": result["causes"][row["cause"]]["name"]} for row in result["by_cause"]]
    assert shares == [
        {"cause": "Philips Hue", "stalls": 3, "during_backups": 0, "start_up_stalls": 1, "held_seconds": 1.2,
         "longest_seconds": 0.5, "typical_seconds": 0.4, "split": None},
        {"cause": "Python, garbage collection", "stalls": 1, "during_backups": 0, "start_up_stalls": 0, "held_seconds": 1.2,
         "longest_seconds": 1.2, "typical_seconds": 1.2, "split": None},
    ]


async def test_names_are_sent_once(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Each row points into the lists of names (rule DASH-09)."""
    watch = loaded_entry.runtime_data
    for _ in range(5):
        watch.record_stall(0.3, HUE)
    result = (await _period(await hass_ws_client(hass)))["result"]
    assert result["causes"] == [{"name": "Philips Hue", "kind": "integration", "link": None}]
    assert len(result["by_cause"]) == 1
    assert result["libraries"] == ["aiohue"]
    assert {tuple(row[3:5]) for row in result["rows"]} == {(0, 0)}


# ---------------------------------------------------------- Back and Forward

async def test_today_steps_back_not_forward(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Today shows its day, Back goes to yesterday, and there is no
    Forward (rule DASH-14)."""
    from homeassistant.util import dt as dt_util

    today = dt_util.now().date()
    result = (await _period(await hass_ws_client(hass)))["result"]
    assert result["day"] == today.isoformat()
    assert result["back"] == (today - timedelta(days=1)).isoformat()
    assert result["forward"] is None
    assert result["is_today"] is True


async def test_a_day_holds_its_own_stalls(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """A day stepped to shows that day's stalls only, from midnight to
    midnight, with the days either side (rule DASH-14)."""
    from homeassistant.util import dt as dt_util

    watch = loaded_entry.runtime_data
    since_midnight = (dt_util.now() - dt_util.start_of_local_day()).total_seconds() / 3600
    await _stall_ago(watch.database, since_midnight + 24 * 2 + 12, "zha")  # three days ago, midday
    await _stall_ago(watch.database, since_midnight + 24 + 12, "hue")  # two days ago, midday
    await _stall_ago(watch.database, 0.01, "mqtt")  # today
    today = dt_util.now().date()
    three = today - timedelta(days=3)
    result = (await _period(await hass_ws_client(hass), "day", three.isoformat()))["result"]
    assert result["period"] == "day"
    assert [row["cause"] for row in result["list"]] == ["Zigbee Home Automation"]
    assert result["day"] == three.isoformat() and result["is_today"] is False
    assert result["back"] == (three - timedelta(days=1)).isoformat()
    assert result["forward"] == (three + timedelta(days=1)).isoformat()
    assert result["since"] == dt_util.as_utc(dt_util.start_of_local_day(three)).isoformat()
    assert result["until"] == dt_util.as_utc(dt_util.start_of_local_day(three + timedelta(days=1))).isoformat()


async def test_today_asked_as_a_day_is_today(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    from homeassistant.util import dt as dt_util

    result = (await _period(await hass_ws_client(hass), "day", dt_util.now().date().isoformat()))["result"]
    assert result["period"] == "today" and result["forward"] is None


async def test_back_stops_at_the_days_kept(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Back goes no further than the 14 days kept; a day outside them,
    in the future, or not a day is refused (rule DASH-14)."""
    from homeassistant.util import dt as dt_util

    client = await hass_ws_client(hass)
    today = dt_util.now().date()
    oldest = (await _period(client, "day", (today - timedelta(days=13)).isoformat()))["result"]
    assert oldest["back"] is None and oldest["forward"] is not None
    for day in ((today - timedelta(days=14)).isoformat(), (today + timedelta(days=1)).isoformat(), "Tuesday"):
        reply = await _period(client, "day", day)
        assert not reply["success"]
        assert reply["error"]["code"] == "not_kept"


async def test_several_days_step_back_to_yesterday(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """A span runs to now: no day shown, nothing after it, and Back goes
    to yesterday (rule DASH-14)."""
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    client = await hass_ws_client(hass)
    yesterday = (dt_util.now().date() - timedelta(days=1)).isoformat()
    for period in ("last_24_hours", "last_7_days", "last_14_days"):
        result = (await _period(client, period))["result"]
        assert (result["day"], result["back"], result["forward"]) == (None, yesterday, None)


# ------------------------------------------------------------- names that open

async def test_names_open_their_pages(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """An integration set up on the house opens its own page, an
    automation its traces, from the run kept or not yet kept (rule
    DASH-15). An integration with no entry here, and an automation
    unknown to the registry, are names in plain words."""
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    MockConfigEntry(domain="hue", title="Hue bridge").add_to_hass(hass)
    er.async_get(hass).async_get_or_create("automation", "automation", "porch_1", suggested_object_id="porch")
    watch = loaded_entry.runtime_data
    watch.record_stall(0.4, HUE)
    ended = watch.today_stalls[-1].ended
    watch.automations.unwritten.append(_run("Porch", ended - timedelta(seconds=2), 3.0, ["hue"]))
    await watch.async_write()
    watch.automations.unwritten.append(_run("Hall", ended - timedelta(seconds=1), 2.0, ["hue"]))
    watch.record_stall(0.3, HUE)
    watch.record_stall(0.25, UNKNOWN)
    result = (await _period(await hass_ws_client(hass)))["result"]
    links = {cause["name"]: cause["link"] for cause in result["causes"]}
    assert links["Philips Hue"] == "/config/integrations/integration/hue"
    assert None in links.values()
    by_name = dict(zip(result["automations"], result["automation_links"], strict=True))
    assert by_name == {"Porch": "/config/automation/trace/porch_1", "Hall": None}


# ------------------------------------------------------------- automations

async def _automations(client, period: str = "today", day: str | None = None) -> dict:
    await client.send_json_auto_id(
        {"type": "latency_sentinel/automations", "period": period, **({"day": day} if day else {})}
    )
    return await client.receive_json()


async def test_each_automation_with_its_runs(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Each automation in the period, with its runs, those a stall held up
    or that held others up, its usual time and its slowest, held-up ones
    first; then the held-up and holding runs, newest first, in stages
    with their slowest steps, written or not yet (rule DASH-17)."""
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util

    er.async_get(hass).async_get_or_create("automation", "automation", "porch_1", suggested_object_id="porch")
    watch = loaded_entry.runtime_data
    now = dt_util.utcnow()
    calm = [_run("Hall", now - timedelta(minutes=m), s, []) for m, s in ((30, 0.2), (20, 0.4), (10, 0.3))]
    held = _run("Porch", now - timedelta(minutes=5), 3.0, ["hue"])
    watch.automations.unwritten.extend([*calm, held])
    await watch.async_write()
    late = _run("Porch", now - timedelta(minutes=1), 1.0, [])
    late.delaying = ["zha"]
    watch.automations.unwritten.append(late)
    result = (await _automations(await hass_ws_client(hass)))["result"]
    assert [(a["name"], a["runs"], a["delayed"], a["delaying"]) for a in result["automations"]] == [
        ("Porch", 2, 1, 1), ("Hall", 3, 0, 0),
    ]
    hall = result["automations"][1]
    assert (hall["usual_seconds"], hall["slowest_seconds"], hall["link"]) == (0.3, 0.4, None)
    assert result["automations"][0]["link"] == "/config/automation/trace/porch_1"
    assert [(r["name"], r["delayed_by"], r["delaying"]) for r in result["runs"]] == [
        ("Porch", [], ["Zigbee Home Automation"]), ("Porch", ["Philips Hue"], []),
    ]
    assert set(result["runs"][0]["stages"]) == {"trigger_to_start", "trigger_to_start_at_most", "conditions", "actions", "waiting_on_purpose",
                                                "waiting_for_its_previous_run"}
    assert (result["runs_total"], result["stalled_runs"], result["queued_runs"]) == (5, 2, 0)
    assert result["day"] == dt_util.now().date().isoformat()


async def test_a_run_that_waited_for_its_previous_run_is_listed(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """A queued run that waited half a second or more for its own
    previous run is listed as held up, with how long, written or not
    yet; a shorter wait is not (rule AUTO-12)."""
    from homeassistant.util import dt as dt_util

    from custom_components.latency_sentinel.automations import Step

    watch = loaded_entry.runtime_data
    now = dt_util.utcnow()

    def waited(minutes: int, seconds: float):
        run = _run("Bath", now - timedelta(minutes=minutes), 0.01, [])
        run.actions_seconds, run.waiting_seconds = seconds + 0.01, seconds
        run.slowest = Step("", "queued", seconds)
        run.slowest_steps = [run.slowest, Step("action/0", "light.turn_on", 0.01)]
        return run

    watch.automations.unwritten.extend([waited(9, 4.08), waited(6, 0.2)])
    await watch.async_write()
    watch.automations.unwritten.append(waited(3, 1.5))
    result = (await _automations(await hass_ws_client(hass)))["result"]
    assert [r["queued_seconds"] for r in result["runs"]] == [1.5, 4.08]
    assert result["runs"][1]["stages"]["waiting_for_its_previous_run"] == 4.08
    assert result["runs"][1]["stages"]["waiting_on_purpose"] == 0
    (bath,) = result["automations"]
    assert (bath["runs"], bath["delayed"], bath["slowest_seconds"]) == (3, 2, 0.01)
    assert (result["runs_total"], result["stalled_runs"], result["queued_runs"]) == (3, 0, 2)


async def test_a_script_another_run_called_has_its_own_line(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """A script another run called and waited for has its own line, and
    its own held-up or holding run, with who called it; the totals count
    each run once, through its caller (rules AUTO-09, DASH-17: a script
    that held Home Assistant was seen only inside the script that called
    it)."""
    from homeassistant.util import dt as dt_util

    from custom_components.latency_sentinel.automations import AutomationRun

    watch = loaded_entry.runtime_data
    now = dt_util.utcnow()

    def script(object_id: str, name: str, started, seconds: float, called_by: str | None) -> AutomationRun:
        run = AutomationRun(f"script.{object_id}", name, started, 0.0, 0.0, seconds, 0.0, seconds, None,
                            kind="script", called_by=called_by)
        run.delaying = ["script"]
        return run

    caller = script("ls_test_run", "LS Test Run", now - timedelta(seconds=10), 0.83, None)
    held = script("ls_test_hold", "LS Test Hold", now - timedelta(seconds=8), 0.82, "script.ls_test_run")
    watch.automations.unwritten.append(held)
    await watch.async_write()
    watch.automations.unwritten.append(caller)
    result = (await _automations(await hass_ws_client(hass)))["result"]
    rows = {a["name"]: a for a in result["automations"]}
    assert set(rows) == {"LS Test Run", "LS Test Hold"}, "written and not yet written, both read"
    assert (rows["LS Test Hold"]["runs"], rows["LS Test Hold"]["delaying"], rows["LS Test Hold"]["called"],
            rows["LS Test Hold"]["called_by"]) == (1, 1, 1, ["LS Test Run"])
    assert (rows["LS Test Run"]["called"], rows["LS Test Run"]["called_by"]) == (0, [])
    assert [(r["name"], r["called_by"]) for r in result["runs"]] == [("LS Test Hold", "LS Test Run"), ("LS Test Run", None)]
    assert (result["runs_total"], result["stalled_runs"]) == (1, 1), "each run counted once, through its caller"


async def test_automations_of_a_day_not_kept_are_refused(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    reply = await _automations(await hass_ws_client(hass), "day", "Tuesday")
    assert reply["error"]["code"] == "not_kept"


# ----------------------------------------------------------------- details

async def test_one_stall_in_full(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """A stall asked for by when it ended, written or not yet, with where
    Home Assistant was held and memory cleared inside it; one not kept is
    said (rules CAUSE-08, DASH-18)."""
    watch = loaded_entry.runtime_data
    watch.record_stall(0.9, HUE, cleared_seconds=0.58)
    first = watch.today_stalls[-1]
    await watch.async_write()
    watch.record_stall(0.3, UNKNOWN)
    second = watch.today_stalls[-1]
    client = await hass_ws_client(hass)
    for stall, cleared in ((first, 0.58), (second, None)):
        await client.send_json_auto_id(
            {"type": "latency_sentinel/stall", "ended": round(stall.ended.timestamp() * 1000)}
        )
        result = (await client.receive_json())["result"]
        assert (result["seconds"], result["cleared_seconds"]) == (stall.seconds, cleared)
    assert result["cause"] == "Not known" and result["where"] == []
    await client.send_json_auto_id({"type": "latency_sentinel/stall", "ended": round(first.ended.timestamp() * 1000)})
    found = (await client.receive_json())["result"]
    assert (found["cause"], found["library"], found["where"], found["snapshots"]) == (
        "Philips Hue", "aiohue", ["hue/light.py:10 update"], 3,
    )
    await client.send_json_auto_id({"type": "latency_sentinel/stall", "ended": 1})
    assert (await client.receive_json())["error"]["code"] == "not_found"


async def test_a_period_carries_its_budget_steps_and_clearings(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Each row says how long memory was cleared inside it, and the period
    carries the budget's steps, written or not (rules CAUSE-08, DASH-18)."""
    from homeassistant.util import dt as dt_util

    from custom_components.latency_sentinel.budget import BudgetStep

    watch = loaded_entry.runtime_data
    watch.record_stall(0.9, HUE, cleared_seconds=0.583)
    watch.record_stall(0.3, HUE)
    step = BudgetStep(dt_util.utcnow(), "over", 1, 0.1, "stalled runs only", 22.0, 110.0)
    watch.budget.unwritten.append(step)
    result = (await _period(await hass_ws_client(hass)))["result"]
    assert sorted(row[6] for row in result["rows"]) == [0, 0.58]
    assert [s["happened"] for s in result["budget_steps"]] == ["over"]


def test_a_restart_after_a_step_down_shows_the_step_back() -> None:
    """Steps recorded before a restart was recorded as a step: the restart
    is shown as the step back to full detail (rules BUD-06, DASH-18;
    three steps down and none back read as never finished)."""
    from datetime import datetime

    from homeassistant.util import dt as dt_util

    from custom_components.latency_sentinel.budget import HAPPENED_STARTED, BudgetStep
    from custom_components.latency_sentinel.events import STARTED, Happening
    from custom_components.latency_sentinel.figures import _with_starts

    def at(minute: int) -> datetime:
        return datetime(2026, 12, 7, 12, minute, tzinfo=dt_util.UTC)

    def step(minute: int, happened: str, level: int) -> BudgetStep:
        return BudgetStep(at(minute), happened, level, 0.1, "paused", 5.6, 112.0)

    downs = [step(15, "down", 1), step(30, "down", 2), step(45, "down", 3)]
    started = [Happening(at(10), STARTED), Happening(at(50), STARTED), Happening(at(55), STARTED)]
    shown = _with_starts(downs, started)
    assert [(s.happened, s.level, s.at) for s in shown] == [
        ("down", 1, at(15)), ("down", 2, at(30)), ("down", 3, at(45)), (HAPPENED_STARTED, 0, at(50))]
    # A step back already recorded, or one up before the restart: nothing added.
    assert _with_starts([*downs, step(48, HAPPENED_STARTED, 0)], started)[-1].at == at(48)
    assert len(_with_starts([step(15, "down", 1), step(40, "up", 0)], started)) == 2
    # A restart before any step, or none at all: the steps as they are.
    assert _with_starts(downs[:1], [Happening(at(10), STARTED)]) == downs[:1]
    assert _with_starts([], started) == []


def test_back_from_a_span_goes_to_yesterday() -> None:
    """A span of days runs to now: Forward has nothing after it, and Back
    goes to yesterday, one day at a time from there (rule DASH-14)."""
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    from custom_components.latency_sentinel.figures import _steps  # noqa: PLC0415

    now = dt_util.utcnow()
    yesterday = (dt_util.as_local(now).date() - timedelta(days=1)).isoformat()
    for span in ("last_24_hours", "last_7_days", "last_14_days"):
        assert _steps(span, None, now) == {"day": None, "back": yesterday, "forward": None, "is_today": False}, span
    assert _steps("today", None, now)["back"] == yesterday


ZHA_JOB = Cause("zha", None, (
    "homeassistant/components/zha/helpers.py:354 in is_default",
    "homeassistant/components/zha/helpers.py:1291 in _async_unregister_stale_devices",
    "homeassistant/components/zha/helpers.py:1221 in async_get_devices_from_network",
    "events.py:94 in _run",
), 1)


async def test_a_stall_says_what_the_integration_was_doing(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Its own line nearest the event loop, in words, from memory and
    again from the file (rule DASH-06)."""
    watch = loaded_entry.runtime_data
    watch.record_stall(0.3, ZHA_JOB)
    watch.record_stall(0.3, HUE)
    client = await hass_ws_client(hass)
    doings = {row["cause"]: row["doing"] for row in (await _period(client))["result"]["list"]}
    assert doings == {"Zigbee Home Automation": "get devices from network", "Philips Hue": None}
    await watch.async_write()
    assert {row["cause"]: row["doing"] for row in (await _period(client))["result"]["list"]} == doings


def test_names_that_say_nothing_are_passed_over() -> None:
    from custom_components.latency_sentinel.figures import doing_of

    assert doing_of("zha", ["custom_components/zha/x.py:1 in update", "custom_components/zha/x.py:2 in <lambda>"]) == "update"
    assert doing_of("zha", ["homeassistant/components/zha/x.py:2 in __call__"]) == ""
    assert doing_of("zha", ["site-packages/zigpy/x.py:2 in request"]) == ""


def test_automations_scripts_and_wrappers_say_no_job() -> None:
    """Live lines: a script's own code reads only "service handler", and a
    decorator "with marketplace"; the run or the line inside says more
    (rule DASH-06)."""
    from custom_components.latency_sentinel.figures import doing_of

    script = ["<template>:25 in root", "homeassistant/components/script/entity.py:440 in _service_handler"]
    assert doing_of("script", script) == ""
    assert doing_of("automation", ["homeassistant/components/automation/config.py:452 in async_validate_config"]) == ""
    marketplace = [
        "_weakrefset.py:15 in _remove",
        "homeassistant/components/marketplace/websocket/repositories.py:82 in marketplace_repositories_list",
        "homeassistant/components/marketplace/websocket/decorators.py:147 in with_marketplace",
        "homeassistant/components/websocket_api/decorators.py:26 in _handle_async_response",
    ]
    assert doing_of("marketplace", marketplace) == "marketplace repositories list"


# ----------------------------------------------------------------- devices

def _answer(minutes: float, entity: str, device: str, integration: str, outcome: str = "confirmed", *,
            who: str = "", home: int = 30, device_ms: int | None = 300, usual: int | None = 310,
            held: int | None = 0, held_by: str = "", home_held: int | None = 0, answer_held: int | None = 0,
            late: bool = False, waited: int | None = None):
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    from custom_components.latency_sentinel.responses import Answer  # noqa: PLC0415

    sent = dt_util.utcnow() - timedelta(minutes=minutes)
    return Answer(
        dt_util.as_local(sent).date().isoformat(), sent.isoformat(), entity, device, integration, "light.turn_on",
        outcome, who, home, device_ms, usual, waited, held, held_by, True, "", late, False, home_held, answer_held,
    )


async def _devices(client, period: str = "today") -> dict:
    await client.send_json_auto_id({"type": "latency_sentinel/devices", "period": period})
    return await client.receive_json()


async def _device_answers(client, device: str, period: str = "today") -> dict:
    await client.send_json_auto_id({"type": "latency_sentinel/device_answers", "device": device, "period": period})
    return await client.receive_json()


async def test_each_device_slowest_first_by_its_name(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """One row for each device that got commands, slowest first, by the
    name Home Assistant shows, written or not yet; a device known only by
    its entity by the entity's name (rules DASH-04, DASH-20)."""
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
    from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: PLC0415

    zha = MockConfigEntry(domain="zha")
    zha.add_to_hass(hass)
    porch = dr.async_get(hass).async_get_or_create(
        config_entry_id=zha.entry_id, identifiers={("zha", "porch")}, name="Porch light"
    )
    dr.async_get(hass).async_update_device(porch.id, name_by_user="Front porch")
    hass.states.async_set("switch.plug", "on", {"friendly_name": "Kitchen plug"})
    watch = loaded_entry.runtime_data
    watch.responses.unwritten.extend([
        _answer(30, "light.porch", porch.id, "zha", device_ms=300, home=40, held=320, held_by="hue"),
        _answer(20, "light.porch", porch.id, "zha", device_ms=520, home=20),
        _answer(15, "light.porch", porch.id, "zha", "no_response", device_ms=None, waited=10000),
        _answer(10, "switch.plug", "", "mqtt", device_ms=90),
    ])
    await watch.async_write()
    watch.responses.unwritten.append(_answer(5, "light.porch", porch.id, "zha", "failed", device_ms=None))
    client = await hass_ws_client(hass)
    reply = await _devices(client)
    assert reply["success"], reply
    rows = reply["result"]["devices"]
    assert [row["name"] for row in rows] == ["Front porch", "Kitchen plug"]
    porch_row, plug = rows
    assert porch_row["device"] == porch.id and porch_row["link"] == f"/config/devices/device/{porch.id}"
    assert porch_row["integration_name"] == "Zigbee Home Automation"
    assert (porch_row["commands"], porch_row["typical_ms"], porch_row["longest_ms"]) == (4, 410, 520)
    assert (porch_row["held"], porch_row["no_answer"], porch_row["failed"]) == (1, 1, 1)
    assert porch_row["home_typical_ms"] == 30
    assert plug["device"] == "switch.plug" and plug["link"] is None


async def test_the_totals_come_from_the_days_counts(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Each integration's totals from the daily counts, most answers
    first: a day still held here replaces the file's copy of it, and over
    the last 24 hours the whole days are said (rule DASH-20)."""
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    from custom_components.latency_sentinel.responses import ResponseDay  # noqa: PLC0415

    watch = loaded_entry.runtime_data
    today = dt_util.now().date().isoformat()
    yesterday = (dt_util.now().date() - timedelta(days=1)).isoformat()
    watch.responses.today = {"zha": ResponseDay(today, "zha", 5, 5, 5, 0, 0, 0, 1, 1, 0, 0, 0, [100, 200, 300])}
    watch.responses.finished = [ResponseDay(yesterday, "mqtt", 9, 9, 7, 1, 1, 0, 2, 0, 1, 1, 0, [50])]
    await watch.async_write()
    # Today's counts grow after the write; the page reads the newer ones.
    watch.responses.today["zha"].events = 6
    watch.responses.today["zha"].device_ms.append(400)
    client = await hass_ws_client(hass)
    result = (await _devices(client))["result"]
    assert [(t["name"], t["answers"], t["typical_ms"]) for t in result["totals"]] == [("Zigbee Home Automation", 6, 250)]
    assert (result["totals_from"], result["totals_to"]) == (today, today)
    result = (await _devices(client, "last_24_hours"))["result"]
    assert [t["integration"] for t in result["totals"]] == ["mqtt", "zha"]
    mqtt = result["totals"][0]
    assert (mqtt["no_answer"], mqtt["failed"]) == (1, 1)
    assert (mqtt["held_under_half_second"], mqtt["held_half_to_one_second"], mqtt["held_one_second_or_more"]) == (0, 1, 1)
    assert (result["totals_from"], result["totals_to"]) == (yesterday, today)


async def test_a_devices_answers_newest_first_in_three_parts(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """A device's answers, newest first: Home Assistant's own part, a
    stall's hold, named, and the device's time. An answer kept before
    where a stall held it was known keeps Home Assistant's part whole and
    has no hold of its own (rule DASH-20)."""
    watch = loaded_entry.runtime_data
    watch.responses.unwritten.extend([
        _answer(30, "light.porch", "dev1", "zha", home=40, held=640, held_by="hue", home_held=None, answer_held=None),
        _answer(20, "light.porch", "dev1", "zha", home=160, device_ms=520, held=320, held_by="hue",
                home_held=120, answer_held=200),
        _answer(10, "light.porch", "dev1", "zha", device_ms=8200, late=True, who="person"),
        _answer(5, "switch.plug", "", "mqtt"),
    ])
    client = await hass_ws_client(hass)
    reply = await _device_answers(client, "dev1")
    assert reply["success"], reply
    answers = reply["result"]["answers"]
    assert reply["result"]["answers_total"] == 3
    assert [a["device_ms"] for a in answers] == [8200, 520, 300]
    assert answers[0]["late"] and answers[0]["who"] == "person"
    held = answers[1]
    assert (held["home_ms"], held["stall_ms"], held["device_ms"], held["held_by"]) == (40, 320, 520, "Philips Hue")
    before = answers[2]
    assert (before["home_ms"], before["stall_ms"], before["held_ms"]) == (40, None, 640)
    assert (await _device_answers(client, "switch.plug"))["result"]["answers_total"] == 1


async def test_an_integration_that_sent_a_command_is_named_and_linked(
    hass: HomeAssistant, loaded_entry, hass_ws_client
) -> None:
    """An integration that sent a command itself is said by its name,
    with its page where it has one (rules LOOP-19, DASH-20)."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    MockConfigEntry(domain="hue").add_to_hass(hass)
    loaded_entry.runtime_data.responses.unwritten += [
        _answer(10, "light.porch", "dev1", "zha", who="generic_thermostat"),
        _answer(5, "light.porch", "dev1", "zha", who="hue"),
    ]
    reply = await _device_answers(await hass_ws_client(hass), "dev1")
    assert [(a["who"], a["who_name"], a["who_link"]) for a in reply["result"]["answers"]] == [
        ("hue", "Philips Hue", "/config/integrations/integration/hue"),
        ("generic_thermostat", "Generic Thermostat", None),
    ]


async def test_a_devices_answers_are_listed_to_a_limit(
    hass: HomeAssistant, loaded_entry, hass_ws_client, monkeypatch
) -> None:
    from custom_components.latency_sentinel import figures  # noqa: PLC0415

    monkeypatch.setattr(figures, "ANSWERS_LISTED_AT_MOST", 2)
    loaded_entry.runtime_data.responses.unwritten.extend(
        [_answer(m, "light.porch", "dev1", "zha", device_ms=m) for m in (30, 20, 10)]
    )
    client = await hass_ws_client(hass)
    result = (await _device_answers(client, "dev1"))["result"]
    assert result["answers_total"] == 3 and [a["device_ms"] for a in result["answers"]] == [10, 20]


def _command(minutes: float, entity: str, device: str, integration: str, *, who: str = "", turn: int = 5,
             running: int = 10, held: int = 0, held_by: str = "", failed: bool = False, service: str = "light.turn_on",
             seconds_apart: float = 0.0):
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    from custom_components.latency_sentinel.commands import KeptCommand  # noqa: PLC0415

    sent = dt_util.utcnow() - timedelta(minutes=minutes, seconds=seconds_apart)
    return KeptCommand(
        dt_util.as_local(sent).date().isoformat(), sent.isoformat(), entity, device, integration, service, who,
        turn + running + held + 20, turn, running, held, held_by, failed,
    )


async def test_every_device_that_got_a_command_is_listed(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Every device that got a command is listed, whatever its integration:
    Device Sentinel's time where it answered, none where it did not; a
    command and its answer are one; a helper with no device is not a
    device (rules LOOP-19, DASH-20)."""
    watch = loaded_entry.runtime_data
    watch.commands.unwritten.extend([
        _command(30, "light.porch", "dev1", "zha"),
        _command(20, "light.porch", "dev1", "zha", held=300, held_by="hue"),
        _command(10, "fan.attic", "dev2", "esphome", service="fan.turn_on"),
        _command(9, "fan.attic", "dev2", "esphome", service="fan.set_percentage", failed=True),
        _command(5, "timer.oven", "", "timer", service="timer.start"),
    ])
    await watch.async_write()
    # Device Sentinel's answer to the porch light at 30 minutes, sent a
    # moment after Latency Sentinel saw it leave; and one it kept before
    # commands were kept.
    watch.responses.unwritten.extend([
        _answer(30, "light.porch", "dev1", "zha", device_ms=300),
        _answer(60, "light.porch", "dev1", "zha", device_ms=500),
    ])
    client = await hass_ws_client(hass)
    result = (await _devices(client))["result"]
    rows = {row["device"]: row for row in result["devices"]}
    assert list(rows) == ["dev1", "dev2"]
    porch, attic = rows["dev1"], rows["dev2"]
    assert (porch["commands"], porch["answered"], porch["typical_ms"], porch["held"]) == (3, 2, 400, 1)
    assert (attic["commands"], attic["answered"], attic["typical_ms"], attic["longest_ms"]) == (2, 0, None, None)
    assert (attic["failed"], attic["home_typical_ms"]) == (1, 15)
    totals = {t["integration"]: t for t in result["totals"]}
    assert (totals["zha"]["commands"], totals["esphome"]["commands"], totals["esphome"]["answers"]) == (3, 2, 0)
    assert "timer" not in rows and totals["esphome"]["home_typical_ms"] == 15


async def test_a_devices_commands_name_who_sent_them(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """A device opened lists every command, newest first: the automation
    or script by the name Home Assistant shows, opening its traces, the
    action, and whether Device Sentinel timed it (rules DASH-15, DASH-20)."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

    er.async_get(hass).async_get_or_create("automation", "automation", "laundry_id", suggested_object_id="laundry")
    hass.states.async_set("automation.laundry", "on", {"friendly_name": "Light Control - Hall & Laundry"})
    hass.states.async_set("script.notify", "off", {"friendly_name": "Notify All"})
    watch = loaded_entry.runtime_data
    watch.commands.unwritten.extend([
        _command(20, "switch.laundry", "dev3", "mqtt", who="automation.laundry", service="switch.turn_on"),
        _command(10, "switch.laundry", "dev3", "mqtt", who="script.notify", service="switch.turn_off", held=200,
                 held_by="hue"),
        _command(5, "switch.laundry", "dev3", "mqtt", who="person", service="switch.turn_on"),
    ])
    watch.responses.unwritten.append(_answer(20, "switch.laundry", "dev3", "mqtt", device_ms=230))
    client = await hass_ws_client(hass)
    result = (await _device_answers(client, "dev3"))["result"]
    person, script, automation = result["answers"]
    assert (automation["who_name"], automation["who_link"]) == (
        "Light Control - Hall & Laundry", "/config/automation/trace/laundry_id"
    )
    assert automation["answered"] and automation["device_ms"] == 230 and automation["service"] == "switch.turn_on"
    assert (script["who_name"], script["who_link"]) == ("Notify All", "/config/script/trace/script.notify")
    assert not script["answered"] and (script["stall_ms"], script["held_by"]) == (200, "Philips Hue")
    assert (person["who"], person["who_name"], person["answered"]) == ("person", None, False)


def test_matching_commands_to_answers_takes_one_pass() -> None:
    """20,000 commands to one device and their 20,000 answers are matched,
    each to its own, in well under a second; one device asked for alone
    gives the same (rule DASH-20)."""
    import time  # noqa: PLC0415

    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    from custom_components.latency_sentinel import figures  # noqa: PLC0415
    from custom_components.latency_sentinel.commands import KeptCommand  # noqa: PLC0415
    from custom_components.latency_sentinel.responses import Answer  # noqa: PLC0415

    now = dt_util.utcnow()
    sent = [now - timedelta(seconds=i * 60) for i in range(20000)]
    commands = [
        KeptCommand("2026-12-14", at.isoformat(), "switch.relay", "relay", "tasmota", "switch.turn_on", "person",
                    40, 5, 20, 0, "", False) for at in sent
    ]
    answers = [
        Answer("2026-12-14", (at + timedelta(milliseconds=10)).isoformat(), "switch.relay", "relay", "tasmota",
               "switch.turn_on", "confirmed", "person", 30, i, 210, None, 0, "", True, "", False, False, 0, 0)
        for i, at in enumerate(sent)
    ]
    other = KeptCommand("2026-12-14", now.isoformat(), "light.hall", "hall", "zha", "light.turn_on", "person",
                        40, 5, 20, 0, "", False)
    started = time.perf_counter()
    pairs = figures._pairs([*commands, other], answers)
    assert time.perf_counter() - started < 2.0
    assert len(pairs) == 20001
    assert all(p.answer.device_ms == commands.index(p.command) for p in pairs[:50] if p.answer is not None)
    assert sum(1 for p in pairs if p.command is not None and p.answer is not None) == 20000
    alone = figures._pairs([*commands, other], answers, "relay")
    assert len(alone) == 20000 and all(p.item.device_id == "relay" for p in alone)


async def test_an_answer_or_a_run_kept_lights_refresh(hass: HomeAssistant, loaded_entry) -> None:
    """Keeping a device's answer or an automation run moves the change
    marker, so an open dashboard says there is new data (rule DASH-10)."""
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    from custom_components.latency_sentinel.automations import AutomationRun  # noqa: PLC0415

    watch = loaded_entry.runtime_data
    before = watch.change_marker
    watch.responses._keep(_answer(1, "light.porch", "dev1", "zha"))
    assert watch.change_marker == before + 1
    watch.automations._keep(AutomationRun("automation.a", "A", dt_util.utcnow(), 0.0, 0.0, 0.1, 0.0, 0.1, None))
    assert watch.change_marker == before + 2


@pytest.mark.parametrize(
    ("installed", "version", "ready"),
    [(False, None, False), (True, "0.31.5", False), (True, "0.31.6b1", False), (True, "0.31.6", True), (True, "0.32.0", True),
     (True, "dev", True), (True, "unknown", False)],
)
async def test_device_sentinel_is_needed_from_0_31_6(
    hass: HomeAssistant, loaded_entry, hass_ws_client, monkeypatch, installed, version, ready
) -> None:
    """Without Device Sentinel 0.31.6 or later the view says so and
    links to it (rule DASH-20)."""
    from types import SimpleNamespace  # noqa: PLC0415

    from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: PLC0415

    from custom_components.latency_sentinel import figures  # noqa: PLC0415

    if installed:
        MockConfigEntry(domain="device_sentinel").add_to_hass(hass)

        async def integration(_hass, domain):
            assert domain == "device_sentinel"
            return SimpleNamespace(version=version)

        monkeypatch.setattr(figures, "async_get_integration", integration)
    client = await hass_ws_client(hass)
    shown = (await _devices(client))["result"]["device_sentinel"]
    assert shown == {
        "version": version if installed else None, "ready": ready, "needed": "0.31.6",
        "url": "https://github.com/TheThinkingHome/device_sentinel",
    }


async def test_devices_of_a_day_not_kept_are_refused(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    client = await hass_ws_client(hass)
    for kind, extra in (("devices", {}), ("device_answers", {"device": "x"})):
        await client.send_json_auto_id({"type": f"latency_sentinel/{kind}", "period": "day", "day": "2001-01-01", **extra})
        reply = await client.receive_json()
        assert reply["error"]["code"] == "not_kept"



async def test_what_each_stall_was_working_on_by_its_name(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Each stall says the entity or service call it was working on, an
    entity by the name Home Assistant shows with its entity ID, written
    or not yet, in the list and on Details; a stall with none says
    nothing (rules CAUSE-09, DASH-04, DASH-18)."""
    hass.states.async_set("sensor.garage_temperature", "21", {"friendly_name": "Garage temperature"})
    watch = loaded_entry.runtime_data
    sensor = Cause("command_line", None, ("subprocess.py:1943 in _execute_child",), 2, "entity:sensor.garage_temperature")
    service = Cause("shell_command", None, ("subprocess.py:1943 in _execute_child",), 2, "service:shell_command.backup_db")
    watch.record_stall(0.9, sensor)
    await watch.async_write()
    watch.record_stall(0.5, service)
    watch.record_stall(0.3, HUE)
    client = await hass_ws_client(hass)
    today = (await _period(client))["result"]
    assert [row["working_on"] for row in today["list"]] == [
        None,
        {"name": "shell_command.backup_db", "id": "shell_command.backup_db"},
        {"name": "Garage temperature", "id": "sensor.garage_temperature"},
    ]
    assert len(today["working_on"]) == 2, "each name sent once"
    held = watch.today_stalls[0]
    await client.send_json_auto_id({"type": "latency_sentinel/stall", "ended": round(held.ended.timestamp() * 1000)})
    found = (await client.receive_json())["result"]
    assert found["working_on"] == {"name": "Garage temperature", "id": "sensor.garage_temperature"}
    hass.states.async_remove("sensor.garage_temperature")
    await client.send_json_auto_id({"type": "latency_sentinel/stall", "ended": round(held.ended.timestamp() * 1000)})
    found = (await client.receive_json())["result"]
    assert found["working_on"] == {"name": "sensor.garage_temperature", "id": "sensor.garage_temperature"}


# --------------------------------------------- what held it, why, felt

async def test_each_stall_says_why_in_plain_words(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """In the list and on Details; a stall whose lines say nothing has no
    reason, and a pile-up names whose work waited instead (rules CAUSE-10,
    DASH-18)."""
    watch = loaded_entry.runtime_data
    process = Cause("command_line", None, ("subprocess.py:1943 in _execute_child",), 2, "entity:sensor.garage")
    watch.record_stall(0.9, process)
    # Stalls end at least a stall's length apart on a house; a stall is
    # found again by the millisecond it ended.
    await asyncio.sleep(0.01)
    watch.record_stall(0.3, HUE)
    client = await hass_ws_client(hass)
    today = (await _period(client))["result"]
    whys = {result_row[1]: result_row[11] for result_row in today["rows"]}
    assert today["whys"][whys[0.9]] == "starting a process" and whys[0.3] == -1, today["rows"]
    (first,) = [stall for stall in watch.today_stalls if stall.cause is process]
    await client.send_json_auto_id({"type": "latency_sentinel/stall", "ended": round(first.ended.timestamp() * 1000)})
    assert (await client.receive_json())["result"]["why"] == "starting a process"


async def test_what_held_a_run_and_whether_it_was_felt(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """A held run set off by motion names its trigger and each stall that
    held it, by Home Assistant's names, and is said as felt; one a clock
    set off is not (rules AUTO-11, LOOP-18)."""
    from homeassistant.util import dt as dt_util

    hass.states.async_set("sensor.garage", "21", {"friendly_name": "Garage temperature"})
    watch = loaded_entry.runtime_data
    now = dt_util.utcnow()
    hold = {"by": "hue", "working_on": "entity:sensor.garage", "why": "starting a process", "seconds": 0.8,
            "step": "action/1 light.turn_on", "caused": False}
    motion = _run("Motion", now - timedelta(minutes=5), 1.0, ["hue"])
    motion.trigger, motion.held = "state of binary_sensor.hall_motion", [hold]
    clock = _run("Night", now - timedelta(minutes=4), 1.0, ["hue"])
    clock.trigger, clock.held = "time", [dict(hold, seconds=1.5)]
    watch.automations.unwritten.extend([motion])
    await watch.async_write()
    watch.automations.unwritten.append(clock)
    client = await hass_ws_client(hass)
    runs = {r["name"]: r for r in (await _automations(client))["result"]["runs"]}
    assert runs["Motion"]["trigger"] == "state of binary_sensor.hall_motion"
    assert runs["Motion"]["held"] == [dict(hold, by="Philips Hue", working_on="Garage temperature")]
    assert (runs["Motion"]["held_seconds"], runs["Motion"]["felt"]) == (0.8, "felt at a switch")
    assert (runs["Night"]["held_seconds"], runs["Night"]["felt"]) == (1.5, None)
    today = (await _period(client))["result"]
    felt = today["felt"]
    assert (felt["at_a_switch"], felt["everywhere"]) == (1, 0)
    # The felt run, so the figure can list it (rule DASH-26).
    assert [(run["name"], run["held_seconds"], run["felt"]) for run in felt["runs"]] == [("Motion", 0.8, "felt at a switch")]


async def test_a_day_holds_its_own_runs_and_not_the_next_days(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """A day ends at midnight, so a run held the day after, and automation
    timing paused the day after, are that day's alone (rules DASH-02,
    LOOP-18)."""
    import sqlite3

    from homeassistant.util import dt as dt_util

    from custom_components.latency_sentinel.budget import AUTOMATIONS_PAUSED

    watch = loaded_entry.runtime_data
    today = dt_util.start_of_local_day()
    noon = dt_util.as_utc(today - timedelta(hours=12))
    hold = {"by": "hue", "working_on": "", "why": "", "seconds": 0.8, "step": "", "caused": False}
    run = _run("Motion", noon, 1.0, ["hue"])
    run.trigger, run.held = "state of binary_sensor.hall_motion", [hold]
    watch.automations.unwritten.append(run)
    await watch.async_write()
    connection = sqlite3.connect(watch.database.path)
    with connection:
        connection.execute(
            "INSERT INTO budget_steps (local_date, at_utc, happened, level, look_seconds, automation_timing,"
            " seconds_per_hour, budget_used_percent) VALUES (?, ?, 'x', 5, 0.1, ?, 30, 150)",
            ((today - timedelta(days=1)).date().isoformat(), noon.isoformat(), AUTOMATIONS_PAUSED))
    connection.close()
    client = await hass_ws_client(hass)
    yesterday, before = ((today - timedelta(days=days)).date().isoformat() for days in (1, 2))
    reply = (await _period(client, "day", yesterday))["result"]
    assert reply["felt"]["at_a_switch"] == 1 and reply["automation_timing_paused"] is True
    reply = (await _period(client, "day", before))["result"]
    assert reply["felt"]["runs"] == [] and reply["felt"]["at_a_switch"] == 0
    assert reply["automation_timing_paused"] is False


async def test_an_update_being_installed_is_not_felt(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Nobody stands at a switch while an update installs for minutes, so
    a stall inside it is never told as felt (rule LOOP-18)."""
    from custom_components.latency_sentinel import commands

    loaded_entry.runtime_data.happenings.note(
        commands.HELD, "hassio", "update.music|dev|person|390632|0|2|613|python|390631|0|0|||")
    today = (await _period(await hass_ws_client(hass)))["result"]
    assert (today["felt"]["at_a_switch"], today["felt"]["everywhere"]) == (0, 0)
    line = next(e for e in today["events"] if e["kind"] == commands.HELD)
    assert "felt" not in line and "felt" not in line["words"]
    assert "under 0.01 s in Home Assistant" in line["words"]


async def test_a_held_command_someone_waited_on_is_counted_as_felt(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    from custom_components.latency_sentinel import commands

    log = loaded_entry.runtime_data.happenings
    log.note(commands.HELD, "zha", "light.porch|dev|person|1400|10|20|900|hue|1300|0|0|entity:sensor.garage|starting a process|")
    log.note(commands.HELD, "zha", "light.porch|dev|automation.x|600|10|20|400|hue|500|0|0|||state of light.kitchen")
    log.note(commands.HELD, "zha", "light.porch|dev|automation.y|600|10|20|400|hue|500|0|0|||time")
    log.note(commands.HELD, "zha", "light.porch|dev|person|200|10|20|100|hue|100|0|0|||")
    today = (await _period(await hass_ws_client(hass)))["result"]
    assert (today["felt"]["at_a_switch"], today["felt"]["everywhere"]) == (1, 1)
    # Each felt command's line says so (rule DASH-26).
    assert sorted(e.get("felt") or "" for e in today["events"] if e["kind"] == commands.HELD) == [
        "", "", "felt at a switch", "felt everywhere"]
    hass.states.async_set("sensor.garage", "21", {"friendly_name": "Garage temperature"})
    today = (await _period(await hass_ws_client(hass)))["result"]
    words = [e["words"] for e in today["events"] if e["kind"] == commands.HELD]
    assert any("(on Garage temperature), starting a process; felt everywhere" in w for w in words), words


@pytest.mark.parametrize("cause", [
    memory_cleared(0.43, 2),
    # As an older file keeps it, with the library named.
    Cause("python", "gc", ("Python clearing out memory: generation 2, 0.430 s",), 0),
], ids=["new", "kept_with_library"])
async def test_garbage_collection_is_said_once(hass: HomeAssistant, loaded_entry, hass_ws_client, cause) -> None:
    """A garbage collection stall is named once: no reason and no library
    repeat its name, in the list or in full (rule CAUSE-07)."""
    watch = loaded_entry.runtime_data
    watch.record_stall(0.43, cause)
    stall = watch.today_stalls[-1]
    client = await hass_ws_client(hass)
    for written in (False, True):
        row = (await _period(client))["result"]["list"][0]
        assert (row["cause"], row["library"], row["why"]) == ("Python, garbage collection", None, None)
        await client.send_json_auto_id({"type": "latency_sentinel/stall", "ended": round(stall.ended.timestamp() * 1000)})
        found = (await client.receive_json())["result"]
        assert (found["cause"], found["library"], found["why"]) == ("Python, garbage collection", None, None)
        if not written:
            await watch.async_write()


async def test_a_stalls_outline_is_sent_by_name_with_its_own_code(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Details gets each step by the name Home Assistant shows, its entity
    ID beside it, and the time no step holds as the cause's own code,
    written or not yet (rule CAUSE-11)."""
    watch = loaded_entry.runtime_data
    hass.states.async_set("sensor.quakes_nearby", "2", {"friendly_name": "Quakes nearby"})
    steps = [(0, "state", "sensor.quakes_nearby", 0.5), (1, "template", "a template trigger", 0.3)]
    watch.record_stall(0.9, HUE, outline=steps, outline_mode="timed")
    first = watch.today_stalls[-1]
    await watch.async_write()
    # Stalls end at least a stall's length apart on a house; apart enough
    # here to be found again by when each ended.
    await asyncio.sleep(0.02)
    watch.record_stall(0.6, HUE, outline=[(0, "not attributed", None, 0.1), *steps], outline_mode="sampled")
    second = watch.today_stalls[-1]
    await asyncio.sleep(0.02)
    watch.record_stall(0.4, HUE)
    third = watch.today_stalls[-1]
    client = await hass_ws_client(hass)
    found = []
    for stall in (first, second, third):
        await client.send_json_auto_id({"type": "latency_sentinel/stall", "ended": round(stall.ended.timestamp() * 1000)})
        found.append((await client.receive_json())["result"]["outline"])
    assert found[0] == {"mode": "timed", "own_seconds": 0.4, "steps": [
        {"depth": 0, "kind": "state", "name": "Quakes nearby", "id": "sensor.quakes_nearby", "seconds": 0.5},
        {"depth": 1, "kind": "template", "name": "a template trigger", "id": None, "seconds": 0.3},
    ]}
    assert found[1]["mode"] == "sampled" and found[1]["steps"][0]["kind"] == "not attributed"
    assert found[1]["own_seconds"] == 0.0
    assert found[2] is None


async def test_causes_say_where_each_causes_time_went(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Each step's time less the steps inside it, by kind; the rest of the
    stall is the cause's own code; counted only from stalls with an
    outline (rule DASH-13)."""
    watch = loaded_entry.runtime_data
    watch.record_stall(1.0, HUE, outline=[(0, "state", "light.porch", 0.6), (1, "template", "sensor.x", 0.4)],
                       outline_mode="timed")
    watch.record_stall(0.5, HUE, outline=[(0, "not attributed", None, 0.1), (0, "template", "sensor.x", 0.2)],
                       outline_mode="sampled")
    watch.record_stall(0.3, HUE)
    watch.record_stall(0.2, UNKNOWN)
    client = await hass_ws_client(hass)
    today = (await _period(client))["result"]
    split = {today["causes"][row["cause"]]["name"]: row["split"] for row in today["by_cause"]}
    assert split["Philips Hue"] == {
        "stalls": 2, "template": 0.6, "state": 0.2, "automation": 0.0, "garbage collection": 0.0,
        "not attributed": 0.1, "own": 0.6,
    }
    assert split["Not known"] is None
    # The same once the stalls are written to the file: a written stall
    # keeps its steps.
    await watch.async_write()
    written = (await _period(client))["result"]
    assert {written["causes"][row["cause"]]["name"]: row["split"] for row in written["by_cause"]} == split


async def test_a_stall_named_for_garbage_collection_says_whose_code_ran(
    hass: HomeAssistant, loaded_entry, hass_ws_client
) -> None:
    """The list and Details name whose code was running beside the
    collection; its outline and Causes put the collection's time with the
    collection, one that came in another thread too, which no step says
    (rules CAUSE-08, DASH-13), written or not yet."""
    watch = loaded_entry.runtime_data
    cause = mostly_collection(HUE, 2.4, 2.2, 2)
    watch.record_stall(2.4, cause, cleared_seconds=2.2, outline=[(0, "state", "light.porch", 0.1)], outline_mode="timed")
    stall = watch.today_stalls[-1]
    client = await hass_ws_client(hass)
    for written in (False, True):
        reply = (await _period(client))["result"]
        assert reply["came_upon"] == ["Philips Hue"]
        assert reply["rows"][0][13] == 0
        assert reply["list"][0]["cause"] == "Python, garbage collection"
        split = reply["by_cause"][0]["split"]
        assert (split["garbage collection"], split["state"], split["own"]) == (2.2, 0.1, 0.1)
        await client.send_json_auto_id({"type": "latency_sentinel/stall", "ended": round(stall.ended.timestamp() * 1000)})
        found = (await client.receive_json())["result"]
        assert (found["came_upon"], found["cleared_seconds"], found["library"]) == ("Philips Hue", 2.2, None)
        assert found["outline"]["steps"][-1] == {
            "depth": 0, "kind": "garbage collection", "name": None, "id": None, "seconds": 2.2}
        assert found["outline"]["own_seconds"] == pytest.approx(0.1)
        if not written:
            await watch.async_write()
    # Said in the outline already: not added again.
    from custom_components.latency_sentinel.figures import outline_split

    outline = [(0, "garbage collection", None, 2.2)]
    assert outline_split(outline, 2.4, 2.2)["garbage collection"] == 2.2


@pytest.mark.parametrize(("where", "peak", "listed"), [
    (("mqtt: 5 waiting", "zha: 3 waiting", "hue: 2 waiting", "others: 9 waiting"), 22,
     [5, 3, 2, ("Other sources", 9), ("Not counted", 3)]),
    (("mqtt: 5 waiting", "zha: 3 waiting", "hue: 2 waiting", "others: 0 waiting"), 10, [5, 3, 2]),
    # Kept before the rest was: the two cannot be told apart.
    (("mqtt: 5 waiting", "zha: 3 waiting", "hue: 2 waiting"), 22, [5, 3, 2, ("Other sources, or not counted", 12)]),
    (("mqtt: 5 waiting", "zha: 3 waiting"), 9, [5, 3, ("Not counted", 1)]),
    # The queue had shortened by the time it was counted again.
    (("mqtt: 5 waiting",), 4, [5]),
    ((), 22, []),
])
async def test_a_pile_ups_list_adds_up_to_its_most(
    hass: HomeAssistant, loaded_entry, hass_ws_client, where, peak, listed
) -> None:
    """A tester's pile-up read 22 waiting over a list of 5, 3 and 2. The
    rest is said, so the list adds up (rule LOOP-12)."""
    watch = loaded_entry.runtime_data
    watch.record_stall(0.4, Cause("many", None, where, 0), seen_by="queue", waiting_peak=peak)
    stall = watch.today_stalls[-1]
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "latency_sentinel/stall", "ended": round(stall.ended.timestamp() * 1000)})
    owners = (await client.receive_json())["result"]["waiting_owners"]
    assert [o["count"] if isinstance(w, int) else (o["name"], o["count"]) for o, w in zip(owners, listed, strict=True)] == listed
    if owners:
        assert sum(o["count"] for o in owners) == max(peak, 5)


async def test_a_wait_for_the_workers_counts_the_rest_too(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """Its list counts busy workers and its most counts waiting jobs, so
    only the workers' own rest is said (rule LOOP-13)."""
    watch = loaded_entry.runtime_data
    where = ("mqtt: 5 busy", "zha: 3 busy", "hue: 2 busy", "others: 4 busy")
    watch.record_stall(0.4, Cause("many", None, where, 0), seen_by="workers", waiting_peak=40)
    stall = watch.today_stalls[-1]
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "latency_sentinel/stall", "ended": round(stall.ended.timestamp() * 1000)})
    owners = (await client.receive_json())["result"]["waiting_owners"]
    assert owners[3:] == [{"name": "Other sources", "count": 4}]


def test_a_commands_line_links_its_entity_and_what_sent_it() -> None:
    """The entity opens Devices at its device, by the device's id or the
    entity when it has none; an automation or a script that sent it opens
    Automations; a person or a word not in the line is no link (rule
    DASH-25)."""
    from custom_components.latency_sentinel.figures import command_links

    words = "Command to cover.dining_shades from automation.scene_blinds_change: 0.00 s in Home Assistant"
    assert command_links("cover.dining_shades|abc123|automation.scene_blinds_change|answered", words) == [
        {"words": "cover.dining_shades", "view": "devices", "device": "abc123"},
        {"words": "automation.scene_blinds_change", "view": "automations", "find": "automation.scene_blinds_change"},
    ]
    assert command_links("switch.plug||person|answered", "Command to switch.plug from a person: 0.01 s") == [
        {"words": "switch.plug", "view": "devices", "device": "switch.plug"},
    ]
    assert command_links("switch.plug||", "A command to Hue held") == []
    assert command_links("broken", "Command to broken") == []


async def test_the_figures_name_the_longest_stall_and_the_stalls_that_held_what_was_felt(
    hass: HomeAssistant, loaded_entry, hass_ws_client
) -> None:
    """The longest stall, the newest of two as long, so its figure opens
    it; and the stalls a felt command fell in, by the cause that held it,
    so Felt by Someone lists them (rule DASH-26)."""
    from custom_components.latency_sentinel import commands

    watch = loaded_entry.runtime_data
    watch.record_stall(0.9, HUE)
    first = watch.today_stalls[-1]
    await asyncio.sleep(0.02)
    watch.record_stall(0.9, HUE)
    newest = watch.today_stalls[-1]
    await asyncio.sleep(0.02)
    watch.record_stall(0.3, UNKNOWN)
    other = watch.today_stalls[-1]
    log = watch.happenings
    log.note(commands.HELD, "zha", "light.porch|dev|person|1400|10|20|900|hue|1300|0|0|||")
    today = (await _period(await hass_ws_client(hass)))["result"]
    ms = lambda stall: round(stall.ended.timestamp() * 1000)  # noqa: E731
    assert today["longest_at"] == ms(newest) != ms(first)
    assert ms(newest) in today["felt"]["stalls"] and ms(first) in today["felt"]["stalls"]
    assert ms(other) not in today["felt"]["stalls"], "held by another cause"


def test_garbage_collection_and_the_steps_not_listed_are_never_the_causes_own_code(hass: HomeAssistant) -> None:
    """Garbage collection is a part of its own wherever it ran, and the
    rows that add up the steps not listed count with their kind (rules
    CAUSE-11, DASH-13)."""
    from custom_components.latency_sentinel.figures import outline_shown, outline_split

    outline = [(0, "state", "light.porch", 0.3), (1, "garbage collection", None, 0.2),
               (0, "garbage collection", None, 0.1), (0, "more: state", "110", 0.22)]
    split = outline_split(outline, 0.77)
    assert {part: round(seconds, 4) for part, seconds in split.items() if seconds} == {
        "state": 0.32, "garbage collection": 0.3, "own": 0.15}
    shown = outline_shown(hass, outline, "timed", 0.77)
    assert shown["steps"][-1] == {
        "depth": 0, "kind": "state", "name": None, "id": None, "seconds": 0.22, "more": 110}
    assert shown["own_seconds"] == 0.15


def test_a_commands_time_too_short_to_show_is_said_in_the_same_words_as_elsewhere() -> None:
    from custom_components.latency_sentinel.figures import fmt_part

    assert [fmt_part(seconds) for seconds in (0.0, 0.0049, 0.005, 2.19)] == [
        "under 0.01 s", "under 0.01 s", "0.01 s", "2.19 s"]


def test_each_cause_that_is_no_integration_has_its_own_kind_on_the_dashboard() -> None:
    """A cause the server names a kind of its own can be chosen under
    Kind, and is named in plain words and aloud (rules DASH-04, DASH-06)."""
    panel = MODULE.read_text(encoding="utf-8")
    for cause in ("python", "homeassistant", "another_thread", "paused"):
        assert figures.stall_kind(cause) == cause
        assert f's.kind === "{cause}"' in panel
        assert cause in figures.NAMES_NOT_INTEGRATIONS and cause in alerts.SAID_NOT_INTEGRATIONS
