# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_cause.py, Version: 0.0.9 (2026-12-21)

"""Naming what was running: by integration, the library too, where in
short paths, names never values, unknown said as unknown, and the
entity or service call it was working on (rules CAUSE-02 to CAUSE-05,
CAUSE-09)."""

from __future__ import annotations

import asyncio
import sys
import threading

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers.entity import Entity

from custom_components.latency_sentinel.cause import (
    UNKNOWN,
    WORKING_ON,
    integration_of,
    library_of,
    name_cause,
    short_path,
    snapshot_of,
    take_snapshot,
    why_of,
    working_on,
)

from .test_harness_timing import block_the_loop

CUSTOM = ("/config/custom_components/alexa_media/media_player.py", 812, "async_update")
CORE = ("/usr/src/homeassistant/homeassistant/components/zha/entity.py", 40, "async_write_ha_state")
HELPER = ("/usr/src/homeassistant/homeassistant/helpers/template/__init__.py", 600, "async_render")
LIBRARY = ("/usr/local/lib/python3.14/site-packages/jinja2/runtime.py", 300, "call")
OURS = ("/config/custom_components/latency_sentinel/loop_watch.py", 150, "_check")
SISTER = ("/config/custom_components/device_sentinel/coordinator.py", 900, "_tick")
ASYNCIO = ("/usr/local/lib/python3.14/asyncio/events.py", 94, "_run")


def test_the_innermost_integration_is_named():
    assert integration_of([LIBRARY, HELPER, CUSTOM, CORE, ASYNCIO]) == "alexa_media"
    assert integration_of([LIBRARY, HELPER, CORE, ASYNCIO]) == "zha"


def test_latency_sentinel_and_device_sentinel_are_named_like_any_other():
    assert integration_of([OURS, ASYNCIO]) == "latency_sentinel"
    assert integration_of([SISTER, ASYNCIO]) == "device_sentinel"


def test_the_library_is_named_when_its_code_is_innermost():
    assert library_of([LIBRARY, HELPER, CORE]) == "jinja2"
    assert library_of([HELPER, LIBRARY]) is None


def test_python_own_lines_are_passed_over_to_find_the_library():
    frozen = ("<frozen abc>", 123, "__subclasscheck__")
    decoder = ("/usr/local/lib/python3.14/json/decoder.py", 345, "decode")
    geojson = ("/usr/local/lib/python3.14/site-packages/geojson/mapping.py", 23, "is_mapping")
    feed = ("/usr/local/lib/python3.14/site-packages/aio_geojson_client/feed.py", 121, "_fetch")
    usgs = ("/usr/src/homeassistant/homeassistant/components/usgs_earthquakes_feed/geo_location.py", 178, "async_update")
    cause = name_cause([[frozen, decoder, geojson, feed, usgs]])
    assert cause.library == "geojson"
    assert cause.integration == "usgs_earthquakes_feed"


def test_the_integration_seen_most_often_is_named():
    cause = name_cause([[CORE, ASYNCIO], [CUSTOM, ASYNCIO], [CUSTOM, ASYNCIO]])
    assert cause.integration == "alexa_media"
    assert cause.snapshots == 3


def test_where_names_files_from_their_package_never_their_full_path():
    cause = name_cause([[LIBRARY, HELPER, CUSTOM, CORE, ASYNCIO, OURS]])
    assert cause.where == (
        "site-packages/jinja2/runtime.py:300 in call",
        "homeassistant/helpers/template/__init__.py:600 in async_render",
        "custom_components/alexa_media/media_player.py:812 in async_update",
        "homeassistant/components/zha/entity.py:40 in async_write_ha_state",
        "events.py:94 in _run",
    )
    assert all("/config" not in line and "/usr" not in line for line in cause.where)
    assert short_path(OURS[0]) == "custom_components/latency_sentinel/loop_watch.py"


def test_home_assistant_own_code_is_named_as_its_core():
    assert integration_of([LIBRARY, HELPER, ASYNCIO]) == "homeassistant"
    assert integration_of([LIBRARY, HELPER, CUSTOM, ASYNCIO]) == "alexa_media"


def test_no_snapshot_or_no_integration_is_unknown():
    assert name_cause([]) is UNKNOWN
    assert name_cause([[]]) is UNKNOWN
    assert name_cause([[LIBRARY, ASYNCIO]]).integration is None
    assert name_cause([]).as_dict()["integration"] == "unknown"


def test_a_snapshot_keeps_names_never_values():
    secret = "the front door code"  # noqa: F841
    snapshot = take_snapshot(threading.get_ident())
    assert snapshot
    for filename, line, function in snapshot:
        assert isinstance(filename, str) and isinstance(line, int) and isinstance(function, str)
    assert "front door" not in repr(snapshot)


MARKET_INNER = ("/usr/src/homeassistant/homeassistant/components/marketplace/base.py", 354, "is_default")
MARKET_OUTER = (
    "/usr/src/homeassistant/homeassistant/components/marketplace/base.py", 1221,
    "async_get_category_repositories_from_catalog",
)


def test_the_integrations_own_job_is_kept_when_it_lies_beyond_the_five():
    """What it was doing (rule CAUSE-02): its line nearest the event loop
    is kept after the innermost five."""
    deep = [LIBRARY] * 6 + [CUSTOM, ("/config/custom_components/alexa_media/__init__.py", 90, "_async_update_data"), ASYNCIO]
    cause = name_cause([deep])
    assert len(cause.where) == 6
    assert cause.where[-1] == "custom_components/alexa_media/__init__.py:90 in _async_update_data"


def test_the_job_is_not_kept_twice_when_it_is_among_the_five():
    cause = name_cause([[MARKET_INNER, MARKET_OUTER, ASYNCIO]])
    assert cause.where == (
        "homeassistant/components/marketplace/base.py:354 in is_default",
        "homeassistant/components/marketplace/base.py:1221 in async_get_category_repositories_from_catalog",
        "events.py:94 in _run",
    )


def test_home_assistants_own_core_keeps_only_the_five():
    core_only = [("/usr/src/homeassistant/homeassistant/core.py", 10, "async_fire")] * 7
    assert len(name_cause([core_only]).where) == 5


# ------------------------------------------------------- working on

# The stand-ins below are compiled as an integration's own file, since
# only an integration's own code is read (rule CAUSE-09).
_STAND_IN = """
import sys
from homeassistant.core import ServiceCall
from homeassistant.helpers.entity import Entity


class Sensor(Entity):
    def __init__(self, entity_id):
        self.entity_id = entity_id

    def update_frame(self):
        return self._inner()

    def _inner(self):
        return sys._getframe()

    def snapshot(self, take):
        return take()

    async def async_update(self, block):
        block(0.6)


class NotAnEntity:
    def frame(self):
        return sys._getframe()


def handler(service: ServiceCall):
    return sys._getframe()


def outer(self, call):
    return handler(call)


async def slow_service(call: ServiceCall, block=None):
    block(0.6)
"""
_stand_in: dict = {}
exec(compile(_STAND_IN, "/config/custom_components/stand_in/sensor.py", "exec"), _stand_in)  # noqa: S102  # nosec B102
_Sensor, _NotAnEntity, _handler = _stand_in["Sensor"], _stand_in["NotAnEntity"], _stand_in["handler"]


def test_code_outside_an_integration_is_not_read():
    """A frame of Home Assistant's core, a library or Python itself is
    passed over, so its values are never read."""

    class Elsewhere(Entity):
        def __init__(self) -> None:
            self.entity_id = "sensor.elsewhere"

        def frame(self):
            return sys._getframe()

    assert working_on(Elsewhere().frame()) is None


def test_an_entity_is_named_by_its_entity_id():
    """The innermost frame whose `self` is an entity names it (rule
    CAUSE-09)."""
    frame = _Sensor("sensor.garage_temperature").update_frame()
    assert working_on(frame) == "entity:sensor.garage_temperature"


def test_a_service_call_is_named_by_its_domain_and_service_never_its_data():
    call = ServiceCall(None, "shell_command", "backup_db", {"password": "the front door code"})
    found = working_on(_handler(call))
    assert found == "service:shell_command.backup_db"
    assert "front door" not in found


def test_something_that_is_no_entity_names_nothing():
    assert working_on(_NotAnEntity().frame()) is None
    assert working_on(None) is None


def test_the_innermost_wins():
    """A service call made from inside an entity's update is named for
    the service, the code nearest where Home Assistant was held."""
    sensor = _Sensor("sensor.outer")
    assert working_on(_stand_in["outer"](sensor, ServiceCall(None, "script", "inner", {}))) == "service:script.inner"


def test_the_name_seen_most_often_is_kept_and_taken_out_of_where():
    marked = [CUSTOM, ASYNCIO, (WORKING_ON, 0, "entity:sensor.a")]
    other = [CUSTOM, ASYNCIO, (WORKING_ON, 0, "entity:sensor.b")]
    cause = name_cause([marked, other, marked])
    assert cause.working_on == "entity:sensor.a"
    assert cause.integration == "alexa_media"
    assert not any("working on" in line for line in cause.where)
    assert name_cause([[CUSTOM, ASYNCIO]]).working_on is None
    assert name_cause([[(WORKING_ON, 0, "entity:sensor.a")]]) == UNKNOWN


def test_a_snapshot_of_this_thread_names_what_it_works_on():
    snapshot = _Sensor("sensor.here").snapshot(lambda: take_snapshot(threading.get_ident()))
    assert snapshot[-1] == (WORKING_ON, 0, "entity:sensor.here")


@pytest.mark.parametrize("kind", ["entity", "service"])
async def test_a_stall_names_the_entity_or_service_it_held(hass: HomeAssistant, loaded_entry, kind: str) -> None:
    """Live: a stall inside an entity's update names the entity, one inside
    a service call names the service, kept with the stall and in the file
    (rules CAUSE-09, STOR-04)."""
    watch = loaded_entry.runtime_data
    await asyncio.sleep(0.3)
    if kind == "entity":
        hass.async_create_task(_Sensor("sensor.slow_command").async_update(block_the_loop))
        expected = "entity:sensor.slow_command"
    else:
        async def slow(call: ServiceCall) -> None:
            await _stand_in["slow_service"](call, block_the_loop)

        hass.services.async_register("shell_command", "backup_db", slow)
        await hass.services.async_call("shell_command", "backup_db", {}, blocking=False)
        expected = "service:shell_command.backup_db"
    await asyncio.sleep(0.8)
    (stall,) = watch.today_stalls
    assert stall.cause.working_on == expected
    assert stall.cause.as_dict()["working_on"] == expected
    assert stall.stored().working_on == expected


async def test_a_command_line_sensor_starting_its_command_is_named(
    hass: HomeAssistant, loaded_entry, monkeypatch
) -> None:
    """A Command Line sensor whose command is slow to start, held where a
    tester's house was held (Python's process start), is named by its
    entity (rule CAUSE-09)."""
    import subprocess  # noqa: PLC0415 - patched for this test alone  # nosec B404

    from homeassistant.setup import async_setup_component  # noqa: PLC0415

    watch = loaded_entry.runtime_data
    started = subprocess.Popen._execute_child
    slow = {"on": False}

    def slow_start(self, *args, **kwargs):
        if slow["on"]:
            block_the_loop(0.6)
        return started(self, *args, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "_execute_child", slow_start)
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "command_line", {"command_line": [
        {"sensor": {"name": "Garage temperature", "command": "echo 21", "scan_interval": 3600}},
    ]})
    await hass.async_block_till_done()
    await asyncio.sleep(0.3)
    stalls_before = len(watch.today_stalls)
    slow["on"] = True
    await hass.services.async_call(
        "homeassistant", "update_entity", {"entity_id": "sensor.garage_temperature"}, blocking=True
    )
    slow["on"] = False
    await asyncio.sleep(0.5)
    found = [s for s in watch.today_stalls[stalls_before:] if s.cause.integration == "command_line"]
    assert found, [s.cause for s in watch.today_stalls]
    print(f"held at: {found[0].cause.where[:2]}; working on {found[0].cause.working_on}")
    assert found[0].cause.working_on == "entity:sensor.garage_temperature"
    assert found[0].cause.as_dict()["why"] == "starting a process"


async def test_a_shell_command_starting_its_command_is_named(hass: HomeAssistant, loaded_entry, monkeypatch) -> None:
    """A Shell Command slow to start its command is named by its service
    (rule CAUSE-09)."""
    import subprocess  # noqa: PLC0415 - patched for this test alone  # nosec B404

    from homeassistant.setup import async_setup_component  # noqa: PLC0415

    watch = loaded_entry.runtime_data
    started = subprocess.Popen._execute_child

    def slow_start(self, *args, **kwargs):
        block_the_loop(0.6)
        return started(self, *args, **kwargs)

    assert await async_setup_component(hass, "shell_command", {"shell_command": {"backup_db": "true"}})
    await asyncio.sleep(0.3)
    stalls_before = len(watch.today_stalls)
    monkeypatch.setattr(subprocess.Popen, "_execute_child", slow_start)
    await hass.services.async_call("shell_command", "backup_db", {}, blocking=True)
    monkeypatch.undo()
    await asyncio.sleep(0.5)
    found = [s for s in watch.today_stalls[stalls_before:] if s.cause.integration == "shell_command"]
    assert found, [s.cause for s in watch.today_stalls]
    assert found[0].cause.working_on == "service:shell_command.backup_db"



# --------------------------------------------------------------- why

@pytest.mark.parametrize(
    ("where", "integration", "why"),
    [
        (["subprocess.py:1943 in _execute_child", "subprocess.py:1039 in __init__"], "command_line", "starting a process"),
        (["site-packages/jinja2/utils.py:5 in __getattribute__"], "script", "rendering a template"),
        (["<template>:1 in root"], "template", "rendering a template"),
        (["homeassistant/helpers/template/__init__.py:9 in is_safe_attribute"], "script", "rendering a template"),
        (["<frozen abc>:1 in __subclasscheck__", "site-packages/geojson/base.py:30 in to_instance"],
         "usgs_earthquakes_feed", "reading the data it received"),
        (["decoder.py:345 in raw_decode"], "rest", "reading the data it received"),
        (["site-packages/numpy/lib/_function_base_impl.py:1 in cov"], "llmvision", "calculating"),
        (["ssl.py:1 in do_handshake"], "unifi", "waiting on the network"),
        (["site-packages/requests/sessions.py:1 in send"], "old_one", "waiting on the network"),
        (["pathlib.py:1 in read_text"], "old_one", "reading or writing a file"),
        (["site-packages/sqlalchemy/engine/base.py:1 in execute"], "old_one", "using a database"),
        (["__init__.py:1100 in emit"], "old_one", "writing to the log"),
        (["<frozen importlib._bootstrap>:1 in _find_and_load"], "old_one", "loading code"),
        (["custom_components/device_sentinel/normalise.py:1412 in damaged_rows",
          "custom_components/device_sentinel/store.py:676 in _save_main"], "device_sentinel", "saving its data"),
        (["homeassistant/helpers/storage.py:1 in _async_write_data"], "core", "saving its data"),
        (["homeassistant/components/websocket_api/messages.py:260 in _message_to_json_bytes_or_none"],
         "websocket_api", "sending updates to open dashboards"),
        (["websocket_api: 3 waiting", "mqtt: 1 waiting"], "websocket_api", "many things waiting at once"),
        ([], "python", None),
        (["homeassistant/components/marketplace/base.py:1 in _async_take"], "marketplace", None),
        (["site-packages/sqlalchemy/event/registry.py:1 in _collection_gced"], "usgs_earthquakes_feed", None),
    ],
)
def test_why_a_stall_happened_in_plain_words(where, integration, why) -> None:
    """Read from where Home Assistant was held, by file and function
    names only; the first reason in the order kept wins, and lines that
    say nothing give none (rule CAUSE-10)."""
    assert why_of(where, integration) == why


def test_a_process_outranks_the_lines_around_it() -> None:
    lines = ["subprocess.py:1943 in _execute_child", "pathlib.py:1 in read_text", "__init__.py:1 in emit"]
    assert why_of(lines) == "starting a process"


def test_a_stall_inside_latency_sentinels_stopwatch_is_not_its_own() -> None:
    """A tester's stall held inside an entity's update, with Latency
    Sentinel's stopwatch around it, is Home Assistant's, never Latency
    Sentinel's; the entity it was timing is what it was working on (rules
    CAUSE-02, CAUSE-09)."""
    snapshot = [
        ("/usr/src/homeassistant/homeassistant/helpers/entity.py", 1420, "async_device_update"),
        ("/config/custom_components/latency_sentinel/updates.py", 181, "timed"),
        ("/usr/src/homeassistant/homeassistant/helpers/entity.py", 1036, "async_update_ha_state"),
        ("/usr/src/homeassistant/homeassistant/util/async_.py", 43, "create_eager_task"),
        ("/usr/src/homeassistant/homeassistant/core.py", 893, "async_create_task_internal"),
        (WORKING_ON, 0, "entity:sensor.solar_illuminance"),
    ]
    cause = name_cause([snapshot])
    assert cause.integration == "homeassistant"
    assert cause.working_on == "entity:sensor.solar_illuminance"
    assert name_cause([[("/config/custom_components/latency_sentinel/figures.py", 12, "_build_rows")]]).integration == (
        "latency_sentinel")


def test_a_stall_inside_the_outlines_stopwatch_names_the_integration_that_called_it() -> None:
    """A template rendered inside an ESPHome state save, with the
    outline's stopwatch around the save and the template, names ESPHome,
    never Latency Sentinel; so does a script step it times (rules
    CAUSE-02, CAUSE-11). Innermost first."""
    snapshot = [
        ("/usr/local/lib/python3.14/site-packages/jinja2/runtime.py", 300, "call"),
        ("/usr/src/homeassistant/homeassistant/helpers/template/__init__.py", 600, "async_render_to_info"),
        ("/config/custom_components/latency_sentinel/outline.py", 300, "timed"),
        ("/usr/src/homeassistant/homeassistant/helpers/event.py", 1100, "_refresh"),
        ("/usr/src/homeassistant/homeassistant/core.py", 2300, "async_set_internal"),
        ("/config/custom_components/latency_sentinel/outline.py", 280, "timed"),
        ("/usr/src/homeassistant/homeassistant/components/esphome/entity.py", 400, "_on_state_update"),
    ]
    assert name_cause([snapshot]).integration == "esphome"
    stepped = [
        ("/usr/src/homeassistant/homeassistant/helpers/script.py", 1300, "_async_step_call_service"),
        ("/config/custom_components/latency_sentinel/outline.py", 520, "__await__"),
        ("/config/custom_components/latency_sentinel/outline.py", 440, "timed"),
        ("/usr/src/homeassistant/homeassistant/helpers/script.py", 900, "_async_run"),
        ("/usr/src/homeassistant/homeassistant/components/template/switch.py", 200, "async_turn_on"),
    ]
    assert name_cause([stepped]).integration == "template"


async def test_the_entity_a_stopwatch_times_is_read(hass: HomeAssistant) -> None:
    """Snapshotted from inside Latency Sentinel's real stopwatch, the
    entity it is timing is named (rule CAUSE-09)."""
    from custom_components.latency_sentinel.updates import UpdateWatch  # noqa: PLC0415

    class Polled(Entity):
        entity_id = "sensor.polled"
        should_poll = True

    seen: list = []

    async def update(entity: Entity) -> None:
        seen.append(snapshot_of(sys._getframe(), working=True))

    timed = UpdateWatch(lambda *line: None)._timed_entity_update(update)
    await timed(Polled())
    (snapshot,) = seen
    assert snapshot[-1] == (WORKING_ON, 0, "entity:sensor.polled")
    assert name_cause([snapshot]).integration != "latency_sentinel"
