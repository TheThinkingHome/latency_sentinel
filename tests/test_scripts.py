# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_scripts.py, Version: 0.0.6 (2026-12-10)

"""Scripts: each run timed on its own, and, when an automation called
it, counted as part of that automation's run (rule AUTO-09)."""

from __future__ import annotations

import asyncio

from homeassistant.components.script import EVENT_SCRIPT_STARTED as HA_EVENT
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component

from custom_components.latency_sentinel.automations import EVENT_SCRIPT_STARTED

from . import test_automations
from .test_automations import _automation, _automations, _run, _slow_one

# The same quick reading and slow command as the automation tests.
read_quickly = test_automations.read_quickly
slow_service = test_automations.slow_service

STALLED = "sensor.latency_sentinel_automations_delayed_or_delaying_today"


async def _scripts(hass: HomeAssistant, **scripts: list[dict]) -> None:
    config = {object_id: {"alias": f"Script {object_id}", "sequence": sequence} for object_id, sequence in scripts.items()}
    assert await async_setup_component(hass, "script", {"script": config})
    await hass.async_block_till_done()


async def _runs(loaded_entry, entity_id: str) -> list:
    """Runs written to the database on the hour included (rule STOR-05)."""
    return await test_automations._runs_of(loaded_entry, entity_id)


async def test_home_assistants_script_event_is_the_one_heard() -> None:
    assert EVENT_SCRIPT_STARTED == HA_EVENT


async def test_a_script_run_on_its_own_is_timed(hass: HomeAssistant, loaded_entry, slow_service) -> None:
    await _scripts(hass, camera=[{"action": "test.slow", "data": {"seconds": 0.3}}, {"delay": {"milliseconds": 200}}])
    await hass.services.async_call("script", "camera", blocking=True)
    await asyncio.sleep(1.0)
    (run,) = await _runs(loaded_entry, "script.camera")
    assert run.kind == "script"
    assert run.called_by is None
    assert 0.18 <= run.waiting_seconds < 0.3
    assert 0.28 <= run.own_seconds < 0.45
    assert run.slowest.kind == "test.slow"


async def test_a_script_an_automation_called_counts_within_that_run(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    """Its true end closes the automation's step, its waits are the
    automation's waits, and its slowest step shows inside that step."""
    await _scripts(
        hass,
        camera=[
            {"action": "test.slow", "data": {"seconds": 0.3}},
            {"delay": {"milliseconds": 400}},
            {"action": "test.slow", "data": {"seconds": 0.05}},
        ],
    )
    await _automations(
        hass,
        _automation(
            "motion",
            [
                {
                    "parallel": [
                        {"sequence": [{"action": "script.camera"}]},
                        {"sequence": [{"delay": {"milliseconds": 100}}]},
                    ]
                }
            ],
        ),
    )
    await _run(hass, 2.0)
    (script,) = await _runs(loaded_entry, "script.camera")
    (automation,) = await _runs(loaded_entry, "automation.test_motion")
    assert script.called_by == "automation.test_motion"
    step = automation.slowest
    assert step.kind == "script.camera"
    assert step.at_most is False
    assert 0.7 <= step.seconds < 1.0
    assert step.inside is not None
    assert step.inside.kind == "test.slow"
    assert 0.28 <= step.inside.seconds < 0.45
    assert 0.38 <= automation.waiting_seconds < 0.5
    assert automation.own_seconds < automation.actions_seconds - 0.35


async def test_a_stall_in_a_called_scripts_step_is_one_the_automation_caused(
    hass: HomeAssistant, loaded_entry
) -> None:
    async def hold(call: ServiceCall) -> None:
        _slow_one().hold_the_loop(0.5)

    hass.services.async_register("slow_one", "hold", hold)
    await _scripts(hass, camera=[{"action": "slow_one.hold"}])
    await _automations(hass, _automation("caller", [{"action": "script.camera"}]))
    await asyncio.sleep(0.3)
    await _run(hass, 2.0)
    (automation,) = await _runs(loaded_entry, "automation.test_caller")
    (script,) = await _runs(loaded_entry, "script.camera")
    assert automation.delaying == ["slow_one"]
    assert script.delaying == ["slow_one"]
    # Counted once, through the automation that called it.
    assert loaded_entry.runtime_data.automations.stalled_today == 1
    assert hass.states.get(STALLED).state == "1"


async def test_a_script_started_without_waiting_is_not_tied_to_its_caller(
    hass: HomeAssistant, loaded_entry, slow_service
) -> None:
    """`script.turn_on` starts it and moves on: the automation's step is
    the start alone, and the script stands on its own."""
    await _scripts(hass, camera=[{"action": "test.slow", "data": {"seconds": 0.4}}])
    await _automations(
        hass, _automation("starter", [{"action": "script.turn_on", "target": {"entity_id": "script.camera"}}])
    )
    await _run(hass, 1.5)
    (automation,) = await _runs(loaded_entry, "automation.test_starter")
    (script,) = await _runs(loaded_entry, "script.camera")
    assert script.called_by is None
    assert automation.slowest.inside is None
    assert automation.own_seconds < 0.3
