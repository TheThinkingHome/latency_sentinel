# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_dashboard.py, Version: 0.0.5 (2026-12-07)

"""The dashboard: its sidebar entry, admins only, the file behind it,
and the figures its Today view is given (rules DASH-01 to DASH-05)."""

from __future__ import annotations

import hashlib
import shutil
import subprocess  # nosec B404 - runs the page's own code with Node.js
from datetime import timedelta
import json
from pathlib import Path

import pytest
from homeassistant.core import CoreState, HomeAssistant

from custom_components.latency_sentinel.cause import UNKNOWN, Cause, memory_cleared

MODULE = Path(__file__).parent.parent / "custom_components" / "latency_sentinel" / "frontend" / "panel.js"
MANIFEST_VERSION = json.loads((MODULE.parent.parent / "manifest.json").read_text())["version"]
DIGEST = hashlib.sha256(MODULE.read_bytes()).hexdigest()[:12]
HUE = Cause("hue", "aiohue", ("hue/light.py:10 update",), 3)




def _panel(hass: HomeAssistant):
    return hass.data.get("frontend_panels", {}).get("latency-sentinel")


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
    """A page left open costs nothing between presses (rule DASH-02)."""
    source = MODULE.read_text()
    assert "setInterval" not in source
    assert "setTimeout" not in source


# ---------------------------------------------------------------- the commands

async def test_status_names_the_version_and_the_file_served(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    reply = await _ask(await hass_ws_client(hass), "status")
    assert reply["success"]
    assert reply["result"]["version"] == MANIFEST_VERSION
    assert reply["result"]["panel"] == DIGEST
    assert reply["result"]["monitoring"] is True


async def test_an_empty_day(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    reply = await _ask(await hass_ws_client(hass), "today")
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
    today = (await _ask(await hass_ws_client(hass), "today"))["result"]
    assert today["stalls"] == 3
    assert today["held_seconds"] == pytest.approx(1.28)
    assert today["longest_seconds"] == pytest.approx(0.72)
    assert [row["cause"] for row in today["list"]] == [
        "Not known",
        "Python, clearing out memory",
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
    today = (await _ask(await hass_ws_client(hass), "today"))["result"]
    assert today["stalls"] == 1
    assert today["start_up_stalls"] == 1
    assert today["held_seconds"] == pytest.approx(0.3)
    assert today["longest_seconds"] == pytest.approx(0.3)
    assert [row["during_start_up"] for row in today["list"]] == [False, True]


async def test_a_cause_that_is_no_integration_keeps_its_own_name(
    hass: HomeAssistant, loaded_entry, hass_ws_client
) -> None:
    loaded_entry.runtime_data.record_stall(0.3, Cause("not_a_real_domain", None, (), 1))
    today = (await _ask(await hass_ws_client(hass), "today"))["result"]
    assert today["list"][0]["cause"] == "not_a_real_domain"


async def test_the_list_reads_past_the_days_limit_held_in_memory(
    hass: HomeAssistant, loaded_entry, hass_ws_client, monkeypatch
) -> None:
    """The record in memory stops at the day's limit (rule LOOP-07); the
    file does not, so the page counts every stall."""
    from custom_components.latency_sentinel import loop_watch

    monkeypatch.setattr(loop_watch, "STALLS_KEPT_PER_DAY", 2)
    watch = loaded_entry.runtime_data
    for seconds in (0.2, 0.3, 0.4):
        watch.record_stall(seconds, HUE)
    await watch.async_write()
    watch.record_stall(0.5, HUE)
    assert len(watch.today_stalls) == 2
    today = (await _ask(await hass_ws_client(hass), "today"))["result"]
    assert today["stalls"] == 4
    assert today["held_seconds"] == pytest.approx(1.4)
    assert [row["seconds"] for row in today["list"]] == [0.5, 0.4, 0.3, 0.2]


async def test_the_list_stops_at_the_newest(hass: HomeAssistant, loaded_entry, hass_ws_client, monkeypatch) -> None:
    from custom_components.latency_sentinel import figures

    monkeypatch.setattr(figures, "LISTED_AT_MOST", 2)
    watch = loaded_entry.runtime_data
    for seconds in (0.2, 0.3, 0.4):
        watch.record_stall(seconds, HUE)
    today = (await _ask(await hass_ws_client(hass), "today"))["result"]
    assert today["stalls"] == 3
    assert [row["seconds"] for row in today["list"]] == [0.4, 0.3]


async def test_each_stall_says_its_kind(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    """The Kind chip's groups (rule DASH-06)."""
    watch = loaded_entry.runtime_data
    watch.record_stall(0.3, HUE)
    watch.record_stall(0.7, memory_cleared(0.7, 2))
    watch.record_stall(0.25, UNKNOWN)
    today = (await _ask(await hass_ws_client(hass), "today"))["result"]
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
    today = (await _ask(await hass_ws_client(hass), "today"))["result"]
    assert today["list"][1]["automations"] == ["Porch lights", "Hall"]
    assert today["automation_timing_paused_today"] is False


async def test_paused_automation_timing_is_said(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    from custom_components.latency_sentinel.const import AUTOMATIONS_PAUSED

    loaded_entry.runtime_data.automations.set_mode(AUTOMATIONS_PAUSED)
    today = (await _ask(await hass_ws_client(hass), "today"))["result"]
    assert today["automation_timing_paused_today"] is True


async def test_what_happened_is_given_in_words_newest_first(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    from custom_components.latency_sentinel import events

    log = loaded_entry.runtime_data.happenings
    log.note(events.UPDATED, "homeassistant", "2026.11.3 to 2026.12.0")
    log.note(events.RELOADED, "automation", "reload")
    log.note(events.FAILED, "not_a_real_domain", "setup_retry")
    today = (await _ask(await hass_ws_client(hass), "today"))["result"]
    assert [event["words"] for event in today["events"]] == [
        "not_a_real_domain failed to load, retrying",
        "Automation reloaded",
        "Home Assistant updated, 2026.11.3 to 2026.12.0",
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
    today = (await _ask(await hass_ws_client(hass), "today"))["result"]
    assert today["monitoring"] is False


async def test_the_stalls_are_read_back_after_a_restart(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    loaded_entry.runtime_data.record_stall(0.4, HUE)
    await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    today = (await _ask(await hass_ws_client(hass), "today"))["result"]
    assert today["stalls"] == 1
    assert today["list"][0]["cause"] == "Philips Hue"


@pytest.mark.parametrize("kind", ["status", "today"])
async def test_only_admins_may_ask(
    hass: HomeAssistant, loaded_entry, hass_ws_client, hass_read_only_access_token, kind: str
) -> None:
    reply = await _ask(await hass_ws_client(hass, hass_read_only_access_token), kind)
    assert not reply["success"]
    assert reply["error"]["code"] == "unauthorized"


async def test_not_loaded_is_said(hass: HomeAssistant, loaded_entry, hass_ws_client) -> None:
    client = await hass_ws_client(hass)
    await hass.config_entries.async_unload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    reply = await _ask(client, "today")
    assert reply["error"]["code"] == "not_loaded"
