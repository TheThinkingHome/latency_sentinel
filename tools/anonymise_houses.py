# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tools/anonymise_houses.py, Version: 0.0.8 (2026-12-17)

"""Build the committed house set from real houses' files.

The test suite reads real houses' recordings, because no constructed
house has their shape: thousands of automation runs, stalls with real
stacks, commands and their answers. Those recordings name a person's
rooms, devices and automations, which is a floor plan, so what goes
into the repository is an anonymized copy, and the real files stay with
the owner in a private archive.

    python tools/anonymise_houses.py RAW_DIR OUT_DIR --key house_aliases.json

RAW_DIR holds `houses.json`, which gives each house its time zone and
how many of its last days to keep:

    {"reference": {"time_zone": "America/Guayaquil", "days": 3}, ...}

and one folder per house holding its database copy
(`latency_sentinel*.db`) and its diagnostics download
(`config_entry-latency_sentinel-*.json`). A house that sent only the
download has its stalls, its events and its daily totals rebuilt from
it, since the download carries today's stalls whole. OUT_DIR receives
one folder per house with `latency_sentinel.db` in the current layout.

What is replaced, with the same stand-in everywhere it occurs:

- every entity id, as `<domain>.<domain>_<n>`, except a service name
  such as `light.turn_on`;
- every automation's and script's name, as "Automation <n>";
- every registry id, 32 hex characters, and every config entry id;
- a code location outside Home Assistant, its libraries and custom
  integrations, as `config/file_<n>.py`;
- the name of an event a run was triggered by, unless it is one of
  Home Assistant's own;
- anything holding template text, as "template";
- network addresses and hardware addresses.

Integration names, code locations in published code, timestamps and
every measured number stay as they are: they carry the shape the tests
need and say nothing about a person.

The alias key, `--key`, is the owner's and is never committed. It maps
each real value to its stand-in, house by house, so a refresh's diff
shows what changed rather than churning every line.

The output is proven rather than trusted: after writing, every text
value in every table is checked against each real value the run
replaced, and for addresses, and the run fails if any is found. A word
the tool never knew as a name it cannot find, so the owner reads the
diff of each refresh before it is committed.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DATABASE_SOURCE = ROOT / "custom_components" / "latency_sentinel" / "database.py"

# Tables kept whole: one row per day, small. The rest keep their last days.
WHOLE_TABLES = ("meta", "days", "daily_totals", "update_days", "answer_days")

# Domains whose `<domain>.<object>` is an entity id or a named service.
ENTITY_DOMAINS = frozenset("""
    automation script scene light switch sensor binary_sensor cover climate fan lock media_player camera
    input_boolean input_number input_select input_text input_datetime input_button button number select
    text siren vacuum water_heater humidifier alarm_control_panel device_tracker person zone sun weather
    notify tts timer counter update event image valve lawn_mower todo calendar conversation shell_command
    rest_command python_script pyscript
    assist_satellite stt wake_word remote group schedule date datetime time ai_task
""".split())

# Actions kept as they are: Home Assistant's own action names say nothing
# about a house.
SERVICES = frozenset("""
    turn_on turn_off toggle reload speak create dismiss trigger press select_option select_next
    select_previous set_value set_datetime lock unlock open open_cover close_cover stop_cover
    set_cover_position play_media media_pause media_play media_stop media_next_track volume_set
    volume_mute send_command set_temperature set_hvac_mode set_preset_mode set_percentage start pause
    cancel finish increment decrement reset announce send_message snapshot record write log
    update_entity host_reboot purge purge_entities image_analyzer video_analyzer return_to_base
    set_fan_mode set_level apply process clear
""".split())

ENTITY = re.compile(r"\b([a-z_]+)\.([a-z0-9_]+)\b")
REGISTRY_ID = re.compile(r"\b[0-9a-f]{32}\b")
ENTRY_ID = re.compile(r"\b01[0-9A-HJKMNP-TV-Z]{24}\b")
IP_ADDRESS = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
HARDWARE_ADDRESS = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
TEMPLATE = re.compile(r"\{\{|\{%")
# A trigger, as Home Assistant describes it, that names nothing of the
# house once its entity ids are replaced.
PLAIN_TRIGGER = re.compile(
    r"^(|time|time pattern|sun|Home Assistant (starting|stopping|started)|"
    r"(numeric )?state of [a-z_]+\.[a-z_]+_\d+|[a-z_]+\.[a-z_]+_\d+ via template|event '[a-z_.]+_\d+')$")
# The words a trigger's description starts with, kept when the rest is
# replaced.
TRIGGER_KINDS = ("mqtt topic", "Tag scanned", "webhook", "device", "zone", "conversation", "calendar",
                 "geo_location", "persistent_notification", "template", "event")
# Two or more capitalised words together, which are often a name. Listed
# for the owner to read; the tool cannot tell a name from a label.
CAPITALISED = re.compile(r"\b[A-Z][a-z]+(?: [A-Z][a-z]+)+\b")
KNOWN_LABELS = frozenset({"Home Assistant", "Home Assistant Container"})
# An event a run was triggered by, as the trigger is described.
EVENT_TRIGGER = re.compile(r"^event '([^']+)'$")
# Home Assistant's own events, which say nothing about a house.
HOME_ASSISTANT_EVENTS = frozenset("""
    state_changed call_service homeassistant_start homeassistant_started homeassistant_stop
    homeassistant_final_write automation_reloaded scene_reloaded script_started automation_triggered
    timer.finished timer.started timer.cancelled mobile_app_notification_action ios.action_fired
    zha_event deconz_event hue_event zwave_js_value_notification zwave_js_notification esphome.voice_assistant
""".split())
PUBLISHED_CODE = ("homeassistant/", "site-packages/", "custom_components/", "<frozen ", "<template>",
                  "<string>", "<probatio-generated>")
WHERE_LINE = re.compile(r"^(?P<path>[^ :]+\.py)(?P<rest>:\d+ in .*)$")


class Aliases:
    """The owner's key: each real value's stand-in, kept between runs."""

    def __init__(self, path: Path, house: str) -> None:
        self.path = path
        self.all: dict[str, dict[str, dict[str, str]]] = json.loads(path.read_text()) if path.exists() else {}
        self.house = self.all.setdefault(house, {})
        self.replaced: set[str] = set()
        # Real values that can also stand alone in free text, and what
        # each becomes there.
        self.sweep: dict[str, str] = {}

    def of(self, kind: str, real: str, make: Callable[[int], str]) -> str:
        """The stand-in for `real`, given the next number of its kind if new."""
        table = self.house.setdefault(kind, {})
        if real not in table:
            table[real] = make(len(table) + 1)
        self.replaced.add(real)
        return table[real]

    def save(self) -> None:
        self.path.write_text(json.dumps(self.all, indent=1, sort_keys=True) + "\n")


def layout() -> tuple[str, int]:
    """The current database layout, read from the integration's source,
    so the tool needs no Home Assistant to run."""
    source = DATABASE_SOURCE.read_text()
    tables = re.search(r'^LAYOUT = """(.*?)"""', source, re.S | re.M)
    version = re.search(r"^LAYOUT_VERSION = (\d+)", source, re.M)
    if not tables or not version:
        sys.exit(f"no layout found in {DATABASE_SOURCE}")
    return tables.group(1), int(version.group(1))


class Cleaner:
    """Replaces whatever names a person or a place in one house's text."""

    def __init__(self, aliases: Aliases) -> None:
        self.aliases = aliases

    def entity(self, match: re.Match[str]) -> str:
        domain, thing = match.groups()
        if domain not in ENTITY_DOMAINS or thing in SERVICES:
            return match.group(0)
        stand_in = self.aliases.of("entity", match.group(0), lambda n: f"{domain}.{domain}_{n}")
        if "_" in thing:
            # A compound object id names a room or a thing on its own,
            # so it is looked for alone too; "home" or "night" is not.
            self.aliases.replaced.add(thing)
            self.aliases.sweep[thing] = stand_in.split(".", 1)[1]
        return stand_in

    def text(self, value: str) -> str:
        """Any free text: ids, addresses, entity ids and template text."""
        if TEMPLATE.search(value):
            return "template"
        if (trigger := EVENT_TRIGGER.match(value)) and trigger.group(1) not in HOME_ASSISTANT_EVENTS:
            event = trigger.group(1)
            stand_in = self.aliases.of("event", event, lambda n: f"event_{n}")
            self.aliases.sweep[event] = stand_in
            return f"event '{stand_in}'"
        value = REGISTRY_ID.sub(lambda m: self.aliases.of("registry_id", m.group(0), lambda n: f"{n:032x}"), value)
        value = ENTRY_ID.sub(lambda m: self.aliases.of("entry_id", m.group(0), lambda n: f"01{n:024d}"), value)
        value = IP_ADDRESS.sub(lambda m: self.aliases.of("ip", m.group(0), lambda n: f"192.0.2.{n % 250 + 1}"), value)
        value = HARDWARE_ADDRESS.sub(
            lambda m: self.aliases.of("hardware", m.group(0), lambda n: f"02:00:00:00:{n // 256 % 256:02x}:{n % 256:02x}"),
            value)
        return ENTITY.sub(self.entity, value)

    def trigger(self, value: str) -> str:
        """How a run was triggered: plain kinds stay; any other keeps its
        kind and gets a stand-in for the rest, such as an MQTT topic that
        carries a device's name."""
        value = self.text(value)
        if PLAIN_TRIGGER.match(value):
            return value
        kind = next((kind for kind in TRIGGER_KINDS if value.startswith(kind)), "trigger")
        return f"{kind} " + self.aliases.of("trigger", value, lambda n: f"trigger_{n}")

    def name(self, value: str, kind: str) -> str:
        """An automation's or script's name."""
        stand_in = self.aliases.of("name", value, lambda n: f"{kind.title()} {n}")
        self.aliases.sweep[value] = stand_in
        return stand_in

    def swept(self, value: str) -> str:
        """Free text with each real name and object id met anywhere in the
        house replaced, such as a run's name inside another run's steps."""
        for real in sorted(self.aliases.sweep, key=len, reverse=True):
            if len(real) >= 4 and real in value:
                value = re.sub(rf"(?<![A-Za-z0-9_]){re.escape(real)}(?![A-Za-z0-9_])",
                               self.aliases.sweep[real], value)
        return value

    def where(self, line: str) -> str:
        """One code location: published code stays, anything else is the
        house's own and gets a stand-in path."""
        if line.startswith(PUBLISHED_CODE) or not (found := WHERE_LINE.match(line)):
            return line
        path = found.group("path")
        if "/" not in path:
            # A file of Python's own, named without its folder.
            return line
        return self.aliases.of("path", path, lambda n: f"config/file_{n}.py") + found.group("rest")

    def where_lines(self, value: str) -> str:
        return json.dumps([self.where(line) for line in json.loads(value)])

    def meta(self, key: str, value: str) -> str:
        if key != "device_states":
            return self.text(value)
        return json.dumps(self._names_out(json.loads(value)))

    def _names_out(self, value: Any) -> Any:
        """Device Sentinel's saved problems: a name becomes a stand-in."""
        if isinstance(value, dict):
            return {
                key: self.aliases.of("device_name", item, lambda n: f"Device {n}")
                if key in ("name", "network_name") and isinstance(item, str) else self._names_out(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [self._names_out(item) for item in value]
        return self.text(value) if isinstance(value, str) else value


def clean_database(path: Path, cleaner: Cleaner) -> None:
    """Every text value in every table, replaced in place; then every one
    swept for the names the first pass met."""
    _clean(path, cleaner, sweep=False)
    _clean(path, cleaner, sweep=True)


def _clean(path: Path, cleaner: Cleaner, *, sweep: bool) -> None:
    connection = sqlite3.connect(path)
    with connection:
        for (table,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            columns = [row[1] for row in connection.execute(f"PRAGMA table_info({table})")]
            key = "key" if table == "meta" else "rowid"
            for row in connection.execute(f"SELECT rowid, * FROM {table}").fetchall():  # noqa: S608
                values = dict(zip(columns, row[1:], strict=True))
                changed = {}
                for column, value in values.items():
                    if not isinstance(value, str) or column == "local_date" or column.endswith("_utc"):
                        continue
                    if sweep:
                        new = cleaner.swept(value)
                    elif table == "meta":
                        if column == "value":
                            new = cleaner.meta(values["key"], value)
                        else:
                            continue
                    elif column == "where_lines":
                        new = cleaner.where_lines(value)
                    elif column == "trigger_source":
                        new = cleaner.trigger(value)
                    elif column == "name" and table == "automation_runs":
                        new = cleaner.name(value, values.get("run_kind") or "automation")
                    else:
                        new = cleaner.text(value)
                    if new != value:
                        changed[column] = new
                if changed:
                    sets = ", ".join(f"{column} = ?" for column in changed)
                    where = (key, values["key"]) if table == "meta" else ("rowid", row[0])
                    connection.execute(f"UPDATE {table} SET {sets} WHERE {where[0]} = ?",  # noqa: S608
                                       (*changed.values(), where[1]))
    if sweep:
        connection.execute("VACUUM")
    connection.close()


def copy_recent(raw: Path, out: Path, days: int) -> None:
    """The house's last `days` days of each long table, and the small
    tables whole, into a fresh file in the current layout."""
    tables, version = layout()
    source = sqlite3.connect(f"file:{raw}?mode=ro", uri=True)
    found = source.execute("SELECT value FROM meta WHERE key = 'layout'").fetchone()
    if not found or int(found[0]) != version:
        sys.exit(f"{raw} is layout {found and found[0]}, the tool reads layout {version}: open it on the current release first")
    dates = [row[0] for row in source.execute("SELECT local_date FROM days ORDER BY local_date DESC LIMIT ?", (days,))]
    since = min(dates) if dates else "0000"
    source.close()
    out.unlink(missing_ok=True)
    target = sqlite3.connect(f"file:{out.resolve()}", uri=True)
    target.executescript(tables)
    target.execute("ATTACH DATABASE ? AS raw", (f"file:{raw.resolve()}?mode=ro",))
    with target:
        for (table,) in target.execute("SELECT name FROM main.sqlite_master WHERE type = 'table'").fetchall():
            columns = ", ".join(row[1] for row in target.execute(f"PRAGMA main.table_info({table})"))
            if table in WHOLE_TABLES:
                target.execute(f"INSERT INTO main.{table} ({columns}) SELECT {columns} FROM raw.{table}")  # noqa: S608
            else:
                target.execute(f"INSERT INTO main.{table} ({columns}) SELECT {columns} FROM raw.{table}"  # noqa: S608
                               " WHERE local_date >= ?", (since,))
    target.execute("DETACH DATABASE raw")
    target.close()


def from_download(download: dict[str, Any], out: Path, time_zone: str) -> None:
    """A house that sent only its diagnostics download: its stalls, its
    events and each day's totals, rebuilt into the current layout."""
    tables, version = layout()
    zone = ZoneInfo(time_zone)
    data = download.get("data", download)

    def local_date(at_utc: str) -> str:
        return datetime.fromisoformat(at_utc).astimezone(zone).date().isoformat()

    out.unlink(missing_ok=True)
    target = sqlite3.connect(out)
    target.executescript(tables)
    with target:
        target.execute("INSERT INTO meta (key, value) VALUES ('layout', ?)", (str(version),))
        stalls = data.get("today_stalls", {})
        totals: dict[tuple[str, str], list[float]] = {}
        for stall in stalls.get("stalls", []) if isinstance(stalls, dict) else stalls:
            cause = stall.get("cause") or {}
            day = local_date(stall["ended_utc"])
            integration = cause.get("integration")
            target.execute(
                "INSERT INTO stalls (local_date, ended_utc, seconds, during_start_up, seen_by, integration, library,"
                " where_lines, snapshots, look_seconds, cleared_seconds, waiting_peak, working_on)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (day, stall["ended_utc"], stall["seconds"], int(stall.get("during_start_up", False)),
                 stall.get("seen_by", "watchdog"), integration, cause.get("library"),
                 json.dumps(cause.get("where", [])), cause.get("snapshots", 0), stall.get("look_seconds"),
                 stall.get("cleared_seconds"), stall.get("waiting_peak"), cause.get("working_on")),
            )
            total = totals.setdefault((day, integration or "unknown"), [0, 0, 0.0, 0.0])
            total[0] += 1
            total[1] += int(stall.get("during_start_up", False))
            total[2] = max(total[2], stall["seconds"])
            total[3] += stall["seconds"]
        for (day, integration), (count, at_start, worst, held) in totals.items():
            target.execute(
                "INSERT INTO daily_totals (local_date, integration, stalls, start_up_stalls, worst_seconds,"
                " total_seconds) VALUES (?, ?, ?, ?, ?, ?)", (day, integration, count, at_start, worst, held))
        for event in data.get("events_today", []):
            target.execute("INSERT INTO events (local_date, at_utc, kind, subject, detail) VALUES (?, ?, ?, ?, ?)",
                           (local_date(event["at_utc"]), event["at_utc"], event["kind"], event.get("subject", ""),
                            event.get("detail", "")))
    target.close()


def capitalised(path: Path) -> list[str]:
    """Every run of capitalised words left, for the owner to read before
    committing: "Automation 12" is a stand-in, "Button Night Table" is
    not."""
    found: set[str] = set()
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    for (table,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        for row in connection.execute(f"SELECT * FROM {table}"):  # noqa: S608
            for value in row:
                if isinstance(value, str):
                    found.update(words for words in CAPITALISED.findall(value) if words not in KNOWN_LABELS)
    connection.close()
    return sorted(found)


def prove(path: Path, aliases: Aliases) -> list[str]:
    """Every text value checked against each real value replaced, and
    for addresses. Returns what was found; empty is clean."""
    real = [re.compile(rf"(?<![a-z0-9_]){re.escape(value)}(?![a-z0-9_])")
            for value in sorted((value for value in aliases.replaced if len(value) >= 4), key=len, reverse=True)]
    found = []
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    for (table,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        for row in connection.execute(f"SELECT * FROM {table}"):  # noqa: S608
            for value in row:
                if not isinstance(value, str):
                    continue
                for name in real:
                    if name.search(value):
                        found.append(f"{table}: {name.pattern!r} in {value[:80]!r}")
                if (address := IP_ADDRESS.search(value)) and not address.group(0).startswith("192.0.2."):
                    found.append(f"{table}: address {address.group(0)}")
    connection.close()
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("raw", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--key", type=Path, required=True, help="the owner's alias key, never committed")
    arguments = parser.parse_args()
    houses = json.loads((arguments.raw / "houses.json").read_text())
    failed = False
    for house, settings in houses.items():
        folder = arguments.raw / house
        target = arguments.out / house / "latency_sentinel.db"
        target.parent.mkdir(parents=True, exist_ok=True)
        aliases = Aliases(arguments.key, house)
        databases = sorted(folder.glob("latency_sentinel*.db"))
        downloads = sorted(folder.glob("config_entry-latency_sentinel-*.json"))
        if databases:
            copy_recent(databases[-1], target, settings.get("days", 3))
        elif downloads:
            from_download(json.loads(downloads[-1].read_text()), target, settings["time_zone"])
        else:
            print(f"{house}: no database and no diagnostics download in {folder}")
            failed = True
            continue
        clean_database(target, Cleaner(aliases))
        aliases.save()
        found = prove(target, aliases)
        if found:
            target.unlink()
            print(f"{house}: NOT WRITTEN, real values remain:", *found[:20], sep="\n  ")
            failed = True
        else:
            print(f"{house}: {target} ({target.stat().st_size // 1024} KiB), {len(aliases.replaced)} values replaced")
            if words := capitalised(target):
                print("  read these before committing:", ", ".join(words))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
