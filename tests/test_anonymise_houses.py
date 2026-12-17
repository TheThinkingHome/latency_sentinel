# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_anonymise_houses.py, Version: 0.0.8 (2026-12-17)

"""The tool that builds the committed houses keeps no name of a
person's house (rule CODE-16)."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

TOOL = Path(__file__).parent.parent / "tools" / "anonymise_houses.py"
_spec = importlib.util.spec_from_file_location("anonymise_houses", TOOL)
assert _spec and _spec.loader
anonymise = importlib.util.module_from_spec(_spec)
sys.modules["anonymise_houses"] = anonymise
_spec.loader.exec_module(anonymise)

PRIVATE = ("master_bath", "Bethany", "Kitchen Lights On", "192.168.68.51", "aa:bb:cc:dd:ee:ff",
           "0123456789abcdef0123456789abcdef", "my_house_scripts", "_james_pad")


def _raw_house(folder: Path) -> None:
    """A database of the current layout holding each kind of private value."""
    tables, version = anonymise.layout()
    folder.mkdir(parents=True)
    connection = sqlite3.connect(folder / "latency_sentinel.db")
    connection.executescript(tables)
    with connection:
        connection.execute("INSERT INTO meta (key, value) VALUES ('layout', ?)", (str(version),))
        connection.execute("INSERT INTO meta (key, value) VALUES ('device_states', ?)",
                           (json.dumps({"faults": {"x": {"name": "Bethany lamp"}}, "outages": {}}),))
        connection.execute("INSERT INTO days (local_date, checks, lateness, processor_seconds) VALUES"
                           " ('2026-12-17', 1, '[]', 0.0)")
        connection.execute(
            "INSERT INTO stalls (local_date, ended_utc, seconds, during_start_up, seen_by, integration, library,"
            " where_lines, snapshots, working_on) VALUES ('2026-12-17', '2026-12-17T10:00:00+00:00', 0.3, 0,"
            " 'watchdog', 'pyscript', NULL, ?, 1, 'entity:light.bethany_socket')",
            (json.dumps(["/config/pyscript/my_house_scripts.py:12 in run",
                         "homeassistant/core.py:1728 in _async_dispatch"]),),
        )
        connection.execute(
            "INSERT INTO automation_runs (local_date, entity_id, name, started_utc, own_seconds, stalled,"
            " conditions_seconds, actions_seconds, waiting_seconds, delayed_by, slowest_kind, trigger_source)"
            " VALUES ('2026-12-17', 'automation.master_bath_lights', 'Kitchen Lights On',"
            " '2026-12-17T10:00:00+00:00', 0.1, 0, 0, 0, 0, '[]', '{{ _james_pad }}', 'event ''master_bath''')",
        )
        connection.execute(
            "INSERT INTO events (local_date, at_utc, kind, subject, detail) VALUES ('2026-12-17',"
            " '2026-12-17T10:00:00+00:00', 'command_held', 'mqtt',"
            " 'light.bethany_socket|0123456789abcdef0123456789abcdef|automation.master_bath_lights|192.168.68.51"
            " aa:bb:cc:dd:ee:ff|light.turn_on')",
        )
    connection.close()


def test_no_private_value_reaches_the_committed_house(tmp_path: Path, monkeypatch) -> None:
    raw = tmp_path / "raw"
    _raw_house(raw / "reference")
    (raw / "houses.json").write_text(json.dumps({"reference": {"time_zone": "UTC", "days": 2}}))
    monkeypatch.setattr(sys, "argv", ["anonymise_houses.py", str(raw), str(tmp_path / "out"),
                                      "--key", str(tmp_path / "key.json")])
    assert anonymise.main() == 0
    written = sqlite3.connect(tmp_path / "out" / "reference" / "latency_sentinel.db")
    text = json.dumps([row for (table,) in written.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
                       for row in written.execute(f"SELECT * FROM {table}")])  # noqa: S608
    for value in PRIVATE:
        assert value not in text, value
    # What the tests need is kept: published code, actions, integrations.
    for kept in ("homeassistant/core.py:1728 in _async_dispatch", "light.turn_on", "pyscript", "command_held"):
        assert kept in text, kept
    # The owner's key maps each real value to its stand-in.
    assert "automation.master_bath_lights" in json.loads((tmp_path / "key.json").read_text())["reference"]["entity"]


def test_a_value_left_behind_stops_the_house_being_written(tmp_path: Path) -> None:
    raw = tmp_path / "raw" / "reference"
    _raw_house(raw)
    aliases = anonymise.Aliases(tmp_path / "key.json", "reference")
    aliases.replaced.add("master_bath")
    assert anonymise.prove(raw / "latency_sentinel.db", aliases)
