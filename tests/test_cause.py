# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_cause.py, Version: 0.0.6 (2026-12-12)

"""Naming what was running: by integration, the library too, where in
short paths, names never values, unknown said as unknown (rules
CAUSE-02 to CAUSE-05)."""

from __future__ import annotations

import threading

from custom_components.latency_sentinel.cause import (
    UNKNOWN,
    integration_of,
    library_of,
    name_cause,
    short_path,
    take_snapshot,
)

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
